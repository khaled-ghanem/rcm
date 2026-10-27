import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  downloadBatchResult,
  errorMessage,
  getBatch,
  getBatchLines,
  getBatchSummary,
  LocalError,
  saveBlob,
  type BatchLinesPage,
  type BatchStatus,
  type BatchSummary,
  type LinesSort,
  type LinesView,
} from "../../shared/api/client";
import { useAuth } from "../auth";
import { Icon } from "../../shared/components/Icon";
import { NameLabelsProvider } from "../components/batch/names";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { MappingPanel } from "../components/MappingPanel";
import { EMPTY_FILTERS, FilterBar } from "../components/batch/FilterBar";
import { FileNumbers, Headline } from "../components/batch/KpiStrip";
import { LineDrawer } from "../components/batch/LineDrawer";
import { LinesTable, type SortState } from "../components/batch/LinesTable";
import { FixFirst, ProblemMap, QualityStrip, WhySection, qualityIssues, type FilterKey, type Filters } from "../components/batch/ProblemMap";
import { useLang, useT, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const PAGE_SIZE = 50;
const VIEWS: { view: LinesView; label: MsgKey }[] = [
  { view: "needs_action", label: "tab.action" },
  { view: "not_assessed", label: "tab.notAssessed" },
  { view: "all", label: "tab.all" },
];

type Phase = "polling" | "ready" | "failed" | "notfound" | "error";

export function BatchPage({ pollMs = 2000 }: { pollMs?: number }) {
  const { id = "" } = useParams();
  const { token } = useAuth();
  const t = useT();
  const { dir, lang } = useLang();
  const fmt = useFmt();
  const navigate = useNavigate();

  const [phase, setPhase] = useState<Phase>("polling");
  const [status, setStatus] = useState<BatchStatus | null>(null);
  const [summary, setSummary] = useState<BatchSummary | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [downloading, setDownloading] = useState(false);

  const [view, setView] = useState<LinesView>("needs_action");
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [qInput, setQInput] = useState("");
  const [sort, setSort] = useState<SortState>({ sort: "amount", order: "desc" });
  const [page, setPage] = useState(1);
  const [data, setData] = useState<BatchLinesPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [linesError, setLinesError] = useState<unknown>(null);
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [showMapping, setShowMapping] = useState(false);
  const tableRef = useRef<HTMLElement>(null);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Poll the batch until it is done, then load the summary once.
  useEffect(() => {
    if (!token || !id) return;
    let alive = true;
    let timer: number | undefined;
    const fail = (e: unknown) => {
      if (!alive) return;
      setError(e);
      setPhase(e instanceof ApiError && e.status === 404 ? "notfound" : "error");
    };
    const run = async () => {
      try {
        const b = await getBatch(token, id);
        if (!alive) return;
        setStatus(b);
        if (b.status === "failed") {
          setError(b.error ? new Error(b.error) : new LocalError("upload.batchFailed"));
          setPhase("failed");
          return;
        }
        if (b.status !== "done") {
          timer = window.setTimeout(run, pollMs);
          return;
        }
        try {
          const s = await getBatchSummary(token, id);
          if (!alive) return;
          setSummary(s);
          setPhase("ready");
        } catch (e) {
          if (e instanceof ApiError && e.code === "not_ready") timer = window.setTimeout(run, pollMs);
          else fail(e);
        }
      } catch (e) {
        fail(e);
      }
    };
    setPhase("polling");
    setError(null);
    setSummary(null);
    void run();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [token, id, pollMs]);

  // The search box applies after a short pause in typing.
  useEffect(() => {
    if (qInput === filters.q) return;
    const h = window.setTimeout(() => {
      setFilters((f) => ({ ...f, q: qInput.trim() }));
      setPage(1);
    }, 300);
    return () => window.clearTimeout(h);
  }, [qInput, filters.q]);

  const query = useMemo(
    () => ({ view, ...filters, sort: sort.sort, order: sort.order, page, page_size: PAGE_SIZE, lang }),
    [view, filters, sort, page, lang],
  );

  useEffect(() => {
    if (phase !== "ready" || !token || !id) return;
    let alive = true;
    setLoading(true);
    setLinesError(null);
    getBatchLines(token, id, query)
      .then((r) => {
        if (!alive) return;
        setData(r);
        setSelected(null);
      })
      .catch((e) => alive && setLinesError(e))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [phase, token, id, query, retry]);

  const scrollToTable = () => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    tableRef.current?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "start" });
  };

  const setFilter = useCallback((key: FilterKey, value: string) => {
    setFilters((f) => ({ ...f, [key]: value }));
    if (key === "q") setQInput(value);
    setPage(1);
  }, []);

  /** Bars and legends toggle: selecting the active value removes the filter. */
  const toggleFilter = (key: FilterKey, value: string) => {
    const on = filters[key] === value;
    setFilter(key, on ? "" : value);
    if (!on) {
      if (view === "not_assessed") changeView("needs_action");
      scrollToTable();
    }
  };

  function changeView(v: LinesView) {
    setView(v);
    setPage(1);
    setSelected(null);
    setSort({ sort: "amount", order: "desc" });
    setFilters((f) => {
      const bad = v === "not_assessed" || (v === "needs_action" && (f.light === "green" || f.light === "grey"));
      return bad ? { ...f, light: "" } : f;
    });
  }

  function clearFilters() {
    setFilters(EMPTY_FILTERS);
    setQInput("");
    setPage(1);
  }

  function onSort(key: LinesSort) {
    setSort((s) => ({ sort: key, order: s.sort === key ? (s.order === "asc" ? "desc" : "asc") : key === "amount" || key === "p_cut" ? "desc" : "asc" }));
    setPage(1);
  }

  function onTabKey(e: KeyboardEvent, i: number) {
    const next = dir === "rtl" ? "ArrowLeft" : "ArrowRight";
    const prev = dir === "rtl" ? "ArrowRight" : "ArrowLeft";
    let j = -1;
    if (e.key === next) j = (i + 1) % VIEWS.length;
    else if (e.key === prev) j = (i + VIEWS.length - 1) % VIEWS.length;
    else if (e.key === "Home") j = 0;
    else if (e.key === "End") j = VIEWS.length - 1;
    if (j < 0) return;
    e.preventDefault();
    changeView(VIEWS[j].view);
    tabRefs.current[j]?.focus();
  }

  async function download() {
    if (!token) return;
    setDownloading(true);
    setError(null);
    try {
      const { blob, filename } = await downloadBatchResult(token, id);
      saveBlob(blob, filename);
    } catch (e) {
      setError(e);
    } finally {
      setDownloading(false);
    }
  }

  const options = useMemo(
    () => ({
      payer: summary?.by_payer.map((g) => g.name) ?? [],
      service: summary?.by_service.map((g) => g.name) ?? [],
      department: summary?.by_department.map((g) => g.name) ?? [],
    }),
    [summary],
  );

  const issues = summary ? qualityIssues(summary.quality) : 0;
  const activeFilters = Object.values(filters).some((v) => v !== "");

  if (phase === "notfound") {
    return (
      <section>
        <ErrorBanner message={t("batch.notFound")} />
        <Link className="btn" to="/upload?type=requests">{t("batch.back")}</Link>
      </section>
    );
  }
  if (phase === "failed" || phase === "error") {
    return (
      <section>
        <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
        <Link className="btn" to="/upload?type=requests">{t("batch.back")}</Link>
      </section>
    );
  }
  if (phase === "polling" || !summary) {
    const pct = status?.rows_total && status.rows_done != null ? Math.round((status.rows_done / status.rows_total) * 100) : null;
    return (
      <section aria-labelledby="batch-h">
        <h2 id="batch-h" className="sr-only">{t("batch.loading")}</h2>
        <div className="status-block" role="status">
          <Spinner label={status?.filename ? t("upload.scoringFile", { filename: status.filename }) : t("batch.loading")} />
          {pct !== null && (
            <>
              <progress max={100} value={pct} aria-label={t("upload.progress")} />
              <span className="muted">{t("upload.rows", { done: status?.rows_done ?? 0, total: status?.rows_total ?? 0 })}</span>
            </>
          )}
        </div>
      </section>
    );
  }

  const lines = data?.lines ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE);
  const { from: pFrom, to: pTo } = summary.period;
  const rows = status?.rows_total ?? summary.totals.lines;
  const emptyKey: MsgKey = activeFilters ? "lines.empty" : view === "needs_action" ? "lines.emptyAction" : view === "not_assessed" ? "lines.emptyNA" : "lines.empty";

  return (
    <NameLabelsProvider labels={summary.labels}>
    <div className="batch-page">
      <header className="batch-head">
        <div>
          <Link className="back-link small" to="/upload?type=requests">{t("batch.back")}</Link>
          <h2 id="batch-h" dir="auto" className="batch-title view-title">{summary.filename}</h2>
          <p className="muted batch-meta">
            {pFrom || pTo ? (
              <span data-testid="batch-period">
                {t("batch.period", { from: fmt.date(pFrom), to: fmt.date(pTo ?? pFrom) })}
              </span>
            ) : null}
            <span>{t("batch.rows", { rows: fmt.num(rows) })}</span>
          </p>
        </div>
      </header>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />

      {summary.file?.kind === "adjudicated" && (
        <aside className="file-note" role="note" data-testid="file-kind-note">
          <Icon name="info" />
          <div>
            <strong>{t("file.adjudicatedTitle")}</strong>
            <p className="small">{t("file.adjudicatedBody")}</p>
          </div>
        </aside>
      )}
      <Headline
        summary={summary}
        downloading={downloading}
        onDownload={() => void download()}
        onShowNotAssessed={() => {
          changeView("not_assessed");
          scrollToTable();
        }}
        onReview={(light) => {
          changeView("needs_action");
          setFilter("light", light);
          scrollToTable();
        }}
      />
      <FixFirst summary={summary} filters={filters} onToggle={toggleFilter} />

      <section ref={tableRef} aria-labelledby="lines-h" className="block lines-section">
        <h2 id="lines-h">{t("table.title")}</h2>
        <div className="tabs" role="tablist" aria-label={t("tabs.label")}>
          {VIEWS.map((v, i) => {
            const count = v.view === "needs_action" ? summary.totals.flagged : v.view === "not_assessed" ? summary.totals.not_assessed : summary.totals.lines;
            const on = view === v.view;
            return (
              <button
                key={v.view}
                ref={(el) => { tabRefs.current[i] = el; }}
                type="button"
                role="tab"
                id={`tab-${v.view}`}
                aria-selected={on}
                aria-controls="lines-panel"
                tabIndex={on ? 0 : -1}
                className={`tab${on ? " is-active" : ""}`}
                onClick={() => changeView(v.view)}
                onKeyDown={(e) => onTabKey(e, i)}
              >
                {t(v.label)} <span className="tab-count"><Ltr>{fmt.num(count)}</Ltr></span>
              </button>
            );
          })}
        </div>
        <div id="lines-panel" role="tabpanel" aria-labelledby={`tab-${view}`}>
          {view === "not_assessed" && (
            <div className="na-note">
              <p>{t("na.lede")}</p>
              {summary.unmapped.length > 0 && (
                <button type="button" className="btn" aria-expanded={showMapping} onClick={() => setShowMapping((v) => !v)}>
                  {showMapping ? t("na.close") : t("na.fix", { count: summary.unmapped.length })}
                </button>
              )}
              {showMapping && summary.unmapped.length > 0 && (
                <MappingPanel
                  unresolved={summary.unmapped}
                  title={t("na.title")}
                  lede={t("na.mappingLede")}
                  note={t("na.mappingNote")}
                  scoreLabel={t("na.reupload")}
                  onScore={() => navigate("/upload?type=requests")}
                />
              )}
            </div>
          )}
          <FilterBar
            view={view}
            filters={filters}
            qInput={qInput}
            onQInput={setQInput}
            options={options}
            onChange={setFilter}
            onClear={clearFilters}
          />
          <ErrorBanner message={linesError == null ? null : errorMessage(linesError, t)} />
          {linesError != null && <button type="button" className="btn" onClick={() => setRetry((n) => n + 1)}>{t("lines.retry")}</button>}
          {loading && <Spinner label={t("lines.loading")} />}
          <p className="muted small count-line" aria-live="polite" data-testid="lines-count">
            {data && !linesError && total > 0 ? t("page.range", { from: fmt.num(from), to: fmt.num(to), total: fmt.num(total) }) : ""}
          </p>
          {data && total === 0 && !loading && !linesError && (
            <div className="empty" role="status">
              <p>{t(emptyKey)}</p>
              {activeFilters && <button type="button" className="btn" onClick={clearFilters}>{t("filter.clear")}</button>}
            </div>
          )}
          {lines.length > 0 && (
            <LinesTable lines={lines} sort={sort} onSort={onSort} onOpen={setSelected} loading={loading} />
          )}
          {pages > 1 && (
            <nav className="pager" aria-label={t("page.label")}>
              <button type="button" className="btn" disabled={page <= 1 || loading} onClick={() => setPage((p) => p - 1)}>{t("page.prev")}</button>
              <span className="muted small">{t("page.of", { page: fmt.num(page), pages: fmt.num(pages) })}</span>
              <button type="button" className="btn" disabled={page >= pages || loading} onClick={() => setPage((p) => p + 1)}>{t("page.next")}</button>
            </nav>
          )}
        </div>
      </section>

      <section aria-labelledby="details-h" className="block details">
        <h2 id="details-h">{t("details.title")}</h2>
        <div className="details-group">
        <Disclosure icon="where" title={t("where.title")} testId="details-where">
          <ProblemMap bare summary={summary} filters={filters} onToggle={toggleFilter} />
        </Disclosure>
        <Disclosure icon="why" title={t("why.title")} testId="details-why">
          <WhySection bare summary={summary} filters={filters} onToggle={toggleFilter} />
        </Disclosure>
        <Disclosure
          icon="quality"
          title={t("quality.title")}
          testId="details-quality"
          defaultOpen={issues > 0}
          badge={issues > 0 ? t("details.toCheck", { n: fmt.num(issues) }) : null}
        >
          <QualityStrip
            bare
            summary={summary}
            onFixNames={() => {
              changeView("not_assessed");
              setShowMapping(true);
              scrollToTable();
            }}
          />
        </Disclosure>
        <Disclosure icon="numbers" title={t("details.numbers")} testId="details-numbers">
          <FileNumbers summary={summary} />
        </Disclosure>
        </div>
      </section>

      {selected !== null && lines[selected] && (
        <LineDrawer
          batchId={id}
          line={lines[selected]}
          hasPrev={selected > 0}
          hasNext={selected < lines.length - 1}
          onPrev={() => setSelected((i) => (i === null ? i : Math.max(0, i - 1)))}
          onNext={() => setSelected((i) => (i === null ? i : Math.min(lines.length - 1, i + 1)))}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
    </NameLabelsProvider>
  );
}
