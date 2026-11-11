"""The owner runs the main server from Control: its state, start and stop, and five allow-listed actions on a deployment.

Control never calls a product's API. Everything goes through AWS with Control's own instance role (teriaq-control-ec2,
docker/iam/README.md; no keys in an env file): EC2 for the server's state, start and stop, and Systems Manager Run
Command with one document, `teriaq-server-action`, that runs only /srv/teriaq/bin/teriaq-action with three checked
values (action, deployment, tag). There is no free shell anywhere: the values are checked here, by the document's
allowed values and patterns, and again by the script.

The owner's sign-in is enough (decision 2026-11-11: no second check per action); the web page asks a plain confirmation
for stop and deploy. Every request and its result go to Control's audit: who, the action, the deployment, the tag, the
command id, the final status and the first 2,000 characters of output, with anything that looks like a secret masked.
One action runs per deployment at a time (409 `action_running`); the server is not stopped while one runs.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from rcm.control.models import Deployment, ServerAction
from rcm.control.schemas import ServerActionIn
from rcm.control.service import audit
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner
from rcm.platform.metering.service import utc

OUTPUT_CHARS = 2000
RECENT = 20
STALE = timedelta(hours=1)  # the document stops a run after 30 minutes; an action still open after an hour is lost
FINAL = frozenset({"success", "failed", "timed_out", "cancelled", "error", "unknown"})
SSM_STATUS = {"Pending": "pending", "InProgress": "in_progress", "Delayed": "in_progress", "Cancelling": "in_progress",
              "Success": "success", "Failed": "failed", "TimedOut": "timed_out", "Cancelled": "cancelled"}
SECRET = re.compile(r"([A-Za-z0-9_]*(?:SECRET|KEY|TOKEN|PASSWORD|PASS)[A-Za-z0-9_]*)\s*[=:]\s*\S+", re.IGNORECASE)


def masked(text: str) -> str:
    """The output kept in Control: secrets masked (the script prints none; this is the second line), then cut."""
    return SECRET.sub(r"\1=[masked]", text)[:OUTPUT_CHARS]


def aws_code(exc: Exception) -> str:
    """A safe name for an AWS failure: its error code, or the exception's type. Never its message."""
    response = getattr(exc, "response", None)
    code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
    return str(code or type(exc).__name__)[:64]


def client(app: FastAPI, service: str) -> Any:
    """A boto3 client with the instance role; tests set `app.state.aws_client` to a stub factory."""
    factory = getattr(app.state, "aws_client", None)
    if factory is not None:
        return factory(service)
    import boto3  # the aws extra, in Control's image

    return boto3.client(service, region_name=app.state.settings.control_server_region)


def deployments(settings) -> list[str]:
    return [d.strip() for d in settings.control_server_deployments.split(",") if d.strip()]


def instance_id(settings) -> str:
    if not settings.control_server_instance_id:
        raise ApiError(503, "server_not_configured", "Set RCM_CONTROL_SERVER_INSTANCE_ID on Control")
    return settings.control_server_instance_id


def public(row: ServerAction) -> dict:
    return json_safe({"id": row.id, "deployment": row.deployment, "action": row.action, "tag": row.tag,
                      "command_id": row.command_id, "status": row.status, "running": row.status not in FINAL,
                      "output": row.output, "requested_by": row.requested_by, "requested_at": row.requested_at,
                      "finished_at": row.finished_at})


def _finish(app: FastAPI, row_id: str, status: str, output: str, at: datetime, full: str = "") -> None:
    """Close an action once: the guarded update makes a second caller (another page, a race) audit nothing. A
    service's provision, deploy or retire then moves the service on (rcm.control.deploys); a backups, backup or
    restore-drill result is kept from the action's whole output (`full`), read strictly (rcm.control.data)."""
    with app.state.sessions.begin() as db:
        done = db.execute(update(ServerAction).where(ServerAction.id == row_id, ServerAction.running.is_not(None))
                          .values(status=status, output=output, finished_at=at, running=None))
        if done.rowcount != 1:
            return
        row = db.get(ServerAction, row_id)
        audit(db, row.requested_by, "server_action_finished", row.id,
              {"action": row.action, "deployment": row.deployment, "tag": row.tag, "command_id": row.command_id,
               "status": status, "output": output})
        finished = {"action": row.action, "deployment": row.deployment, "requested_by": row.requested_by}
    from rcm.control import data, deploys  # they send the next step through this module

    if finished["action"] in ("backups", "backup", "restore-drill", "purge-org"):
        data.record(app, finished["deployment"], finished["action"], row_id, finished["requested_by"], full, status)
    deploys.advance(app, finished["deployment"], finished["action"], status, finished["requested_by"])


def refresh(app: FastAPI, row: ServerAction) -> None:
    """Ask Systems Manager how a running action is doing; close it when it is over, or lost after an hour."""
    if row.status in FINAL or row.running is None:
        return
    settings, sessions, at = app.state.settings, app.state.sessions, datetime.now(UTC)
    if at - utc(row.requested_at) > STALE:
        _finish(app, row.id, "unknown", "", at)
        return
    if not row.command_id:
        return
    try:
        answer = client(app, "ssm").get_command_invocation(CommandId=row.command_id, InstanceId=instance_id(settings))
    except Exception:  # InvocationDoesNotExist right after sending, or AWS out of reach: ask again later
        return
    status = SSM_STATUS.get(str(answer.get("Status")), "in_progress")
    if status in FINAL:
        text = str(answer.get("StandardOutputContent") or "")
        error = str(answer.get("StandardErrorContent") or "")
        # The RESULT line is read on its own, strictly (rcm.control.data); the output kept with the action and in the
        # audit leaves it out, so nothing in it reaches Control unchecked.
        shown = "\n".join(line for line in text.splitlines() if not line.startswith("RESULT "))
        _finish(app, row.id, status, masked(shown + ("\n" + error if error else "")), at, full=text)
    else:
        with sessions.begin() as db:
            db.execute(update(ServerAction).where(ServerAction.id == row.id, ServerAction.running.is_not(None))
                       .values(status=status))


def _release_stale(app: FastAPI, at: datetime) -> None:
    with app.state.sessions() as db:
        lost = [r.id for r in db.scalars(select(ServerAction).where(ServerAction.running.is_not(None)))
                if at - utc(r.requested_at) > STALE]
    for row_id in lost:
        _finish(app, row_id, "unknown", "", at)


def send(app: FastAPI, requested_by: str, deployment: str, action: str, tag: str = "", code: str = "",
         tenant: str = "") -> dict:
    """Send one action through SSM Run Command with the one document: the lock row first (a second action on this
    deployment collides on `running`), then AWS, then the audit. `code` is provision's one-time enrollment code: it
    goes in the document's parameter and nowhere else (not the row, not the audit)."""
    settings, at = app.state.settings, datetime.now(UTC)
    target = instance_id(settings)
    _release_stale(app, at)
    try:
        with app.state.sessions.begin() as db:
            row = ServerAction(deployment=deployment, action=action, tag=tag, running=deployment,
                               requested_by=requested_by, requested_at=at)
            db.add(row)
            db.flush()
            row_id = row.id
    except IntegrityError:
        raise ApiError(409, "action_running", "An action is already running on this deployment") from None
    parameters = {"action": [action], "deployment": [deployment], "tag": [tag]}
    if code:
        parameters["code"] = [code]
    if tenant:  # purge-org's organization (checked by rcm.control.schemas.PurgeIn and by the document's pattern)
        parameters["tenant"] = [tenant]
    try:
        reply = client(app, "ssm").send_command(InstanceIds=[target], DocumentName=settings.control_server_document,
                                                Parameters=parameters, Comment=f"Teriaq Control: {action} {deployment}")
        command_id = str(reply["Command"]["CommandId"])
    except Exception as exc:
        failure = aws_code(exc)
        with app.state.sessions.begin() as db:
            db.execute(update(ServerAction).where(ServerAction.id == row_id).values(
                status="error", running=None, finished_at=datetime.now(UTC)))
            audit(db, requested_by, "server_action_failed", row_id, {"action": action, "deployment": deployment,
                                                                    "tag": tag, "error": failure})
        raise ApiError(502, "aws_error", "AWS did not take the action", [{"code": failure}]) from None
    with app.state.sessions.begin() as db:
        row = db.get(ServerAction, row_id)
        row.command_id, row.status = command_id, "pending"
        audit(db, requested_by, "server_action_requested", row_id, {"action": action, "deployment": deployment,
                                                                   "tag": tag, "command_id": command_id})
        return public(row)


def actionable(db, settings) -> list[str]:
    """What the five actions may name: the deployments set in Control's settings (the demo), and every service that
    is running or failed on the server."""
    from rcm.control.models import ServiceState

    services = [s.service for s in db.scalars(select(ServiceState).where(ServiceState.state.in_(("running", "failed"))))]
    return list(dict.fromkeys(deployments(settings) + sorted(services)))


def _report(node: Deployment | None, at: datetime) -> dict | None:
    if node is None:
        return None
    snapshot = node.snapshot or {}
    return json_safe({"name": node.name, "last_seen": node.last_seen, "release": snapshot.get("release"),
                      "api_ready": snapshot.get("api_ready"),
                      "stale": node.last_seen is None or (at - utc(node.last_seen)).total_seconds() > 300})


def register_server_routes(app: FastAPI) -> None:
    def sessions(request: Request):
        return request.app.state.sessions

    @app.get("/v1/control/server/status")
    def server_status(request: Request, user: User = Depends(require_owner)):
        """The main server's state from EC2, and each deployment's last report to Control."""
        settings, at = request.app.state.settings, datetime.now(UTC)
        instance, error = None, None
        if settings.control_server_instance_id:
            try:
                reply = client(request.app, "ec2").describe_instances(InstanceIds=[settings.control_server_instance_id])
                found = reply["Reservations"][0]["Instances"][0]
                instance = json_safe({"id": found["InstanceId"], "state": found["State"]["Name"],
                                      "type": found.get("InstanceType"), "launched_at": found.get("LaunchTime")})
            except Exception as exc:
                error = aws_code(exc)
        from rcm.control import deploys

        with sessions(request)() as db:
            nodes = {n.name.lower(): n for n in db.scalars(select(Deployment))}
            by_id = {n.id: n for n in nodes.values()}
            running = {r.deployment: public(r) for r in db.scalars(select(ServerAction)
                                                                   .where(ServerAction.running.is_not(None)))}
            services = deploys.states(db, settings)
            names = actionable(db, settings)
        reports = {s["service"]: by_id.get(s.get("deployment_id") or "") for s in services}
        return {"configured": bool(settings.control_server_instance_id), "instance": instance, "error": error,
                "deployments": [{"name": d, "demo": d == "demo", "report": _report(reports.get(d) or nodes.get(d), at),
                                 "running": running.get(d)} for d in names],
                "services": [{**s, "running": running.get(s["service"])} for s in services]}

    def power(request: Request, user: User, verb: str) -> dict:
        settings = request.app.state.settings
        target = instance_id(settings)
        if verb == "stop":
            with sessions(request)() as db:
                if db.scalar(select(ServerAction.id).where(ServerAction.running.is_not(None)).limit(1)):
                    raise ApiError(409, "action_running", "An action is running on the server; stop it after it ends")
        try:
            ec2 = client(request.app, "ec2")
            reply = (ec2.start_instances if verb == "start" else ec2.stop_instances)(InstanceIds=[target])
            changes = reply["StartingInstances" if verb == "start" else "StoppingInstances"][0]
            state = changes["CurrentState"]["Name"]
        except Exception as exc:
            with sessions(request).begin() as db:
                audit(db, user.user_id, f"server_{verb}_failed", target, {"error": aws_code(exc)})
            raise ApiError(502, "aws_error", f"AWS did not {verb} the server", [{"code": aws_code(exc)}]) from None
        with sessions(request).begin() as db:
            audit(db, user.user_id, f"server_{verb}_requested", target, {"state": state})
        return {"instance": target, "state": state}

    @app.post("/v1/control/server/start")
    def start_server(request: Request, user: User = Depends(require_owner)):
        return power(request, user, "start")

    @app.post("/v1/control/server/stop")
    def stop_server(request: Request, user: User = Depends(require_owner)):
        return power(request, user, "stop")

    @app.post("/v1/control/server/actions", status_code=202)
    def send_action(body: ServerActionIn, request: Request, user: User = Depends(require_owner)):
        """Send one action; the answer carries its id and AWS's command id. Its progress: GET .../actions/{id}."""
        with sessions(request)() as db:
            if body.deployment not in actionable(db, request.app.state.settings):
                raise ApiError(422, "unknown_deployment", "No such deployment on the server")
        return send(request.app, user.user_id, body.deployment, body.action, body.tag)

    @app.get("/v1/control/server/actions")
    def recent_actions(request: Request, user: User = Depends(require_owner)):
        """The last 20 actions, the running ones asked about first."""
        with sessions(request)() as db:
            for row in db.scalars(select(ServerAction).where(ServerAction.running.is_not(None))).all():
                refresh(request.app, row)
        with sessions(request)() as db:
            rows = db.scalars(select(ServerAction).order_by(ServerAction.requested_at.desc()).limit(RECENT)).all()
            return {"actions": [public(r) for r in rows]}

    @app.get("/v1/control/server/actions/{action_id}")
    def action_progress(action_id: UUID, request: Request, user: User = Depends(require_owner)):
        with sessions(request)() as db:
            row = db.get(ServerAction, str(action_id))
            if row is None:
                raise ApiError(404, "not_found", "Action not found")
            refresh(request.app, row)
        with sessions(request)() as db:
            return public(db.get(ServerAction, str(action_id)))
