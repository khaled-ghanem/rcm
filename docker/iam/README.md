# IAM for the Teriaq development EC2 instance (not applied: needs the owner's approval)

The instance `i-016f35b58bffb5e84` has no instance profile, so it cannot read the bucket. These files give it the
least it needs: list the bucket, read `models/` and `reference_data/`, and read / write / delete only the application's
own folders (`batches/`, `uploads/`, `exports/`). It cannot change the bucket, its policy, or anything else. IAM roles
cost nothing. No access keys on the instance.

```bash
aws iam create-role --role-name teriaq-dev-ec2 --assume-role-policy-document file://docker/iam/ec2-trust-policy.json
aws iam put-role-policy --role-name teriaq-dev-ec2 --policy-name teriaq-dev-s3 \
    --policy-document file://docker/iam/teriaq-dev-ec2-s3-policy.json
aws iam create-instance-profile --instance-profile-name teriaq-dev-ec2
aws iam add-role-to-instance-profile --instance-profile-name teriaq-dev-ec2 --role-name teriaq-dev-ec2
aws ec2 associate-iam-instance-profile --region us-east-1 --instance-id i-016f35b58bffb5e84 \
    --iam-instance-profile Name=teriaq-dev-ec2        # attaches the role; no restart needed
```

Check from the instance: `aws sts get-caller-identity` shows the role, and
`python scripts/aws_sync.py pull-s3` (with AWS_S3_BUCKET=teriaq-dev-assets-651236577715) brings the models down.

## Control's server actions (step C.4; the owner runs these, an agent never does)

Control (`teriaq-control`, `i-0329b9ccc07cf7ef2`) runs the main server's actions through AWS with a role of
its own, `teriaq-control-ec2`, and no keys. `teriaq-control-ec2-policy.json` allows only:
`ec2:DescribeInstances`; `ec2:StartInstances` and `ec2:StopInstances` on the main server; `ssm:SendCommand` on
the main server with the document `teriaq-server-action` only; `ssm:GetCommandInvocation` and
`ssm:ListCommandInvocations` to read the results. No `iam:*`, no `s3:*`, no terminate. Control stores nothing
in S3, so it needs no bucket access.

```bash
# 1. the document (an SSM Command document that runs only /srv/teriaq/bin/teriaq-action)
aws ssm create-document --region us-east-1 --name teriaq-server-action --document-type Command \
    --document-format JSON --content file://docker/iam/teriaq-server-action.json
#    later changes (step C.5 added the actions provision and retire, the five services as deployments and the
#    parameter code): upload the new content, then make it the version SendCommand runs. No IAM change is needed:
#    the role may run this document, whatever its version.
aws ssm update-document --region us-east-1 --name teriaq-server-action --document-version '$LATEST' \
    --document-format JSON --content file://docker/iam/teriaq-server-action.json
aws ssm update-document-default-version --region us-east-1 --name teriaq-server-action \
    --document-version "$(aws ssm describe-document --region us-east-1 --name teriaq-server-action \
        --query Document.LatestVersion --output text)"

# 2. the role and its instance profile
aws iam create-role --role-name teriaq-control-ec2 \
    --assume-role-policy-document file://docker/iam/ec2-trust-policy.json
aws iam attach-role-policy --role-name teriaq-control-ec2 \
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore  # Session Manager still works
aws iam put-role-policy --role-name teriaq-control-ec2 --policy-name teriaq-control-server-actions \
    --policy-document file://docker/iam/teriaq-control-ec2-policy.json
aws iam create-instance-profile --instance-profile-name teriaq-control-ec2
aws iam add-role-to-instance-profile --instance-profile-name teriaq-control-ec2 --role-name teriaq-control-ec2

# 3. the switch on the Control server: replace its current profile (find the association id first)
aws ec2 describe-iam-instance-profile-associations --region us-east-1 \
    --filters Name=instance-id,Values=i-0329b9ccc07cf7ef2 \
    --query 'IamInstanceProfileAssociations[0].AssociationId'
aws ec2 replace-iam-instance-profile-association --region us-east-1 --association-id <the id above> \
    --iam-instance-profile Name=teriaq-control-ec2
# boto3 runs inside Control's container, one network hop further than the host: allow two hops (IMDSv2 only)
aws ec2 modify-instance-metadata-options --region us-east-1 --instance-id i-0329b9ccc07cf7ef2 \
    --http-tokens required --http-put-response-hop-limit 2
```

Check: `make server-ssh` is unchanged (the main server keeps `teriaq-dev-ec2`); `ssh -F scripts/ssh_config
teriaq-control` still works (AmazonSSMManagedInstanceCore); then Control's "Main server" page shows the state.
The other steps (the read-only clone, `make server-install`, Control's settings) are in docs/OPERATIONS.md,
"Server actions".
