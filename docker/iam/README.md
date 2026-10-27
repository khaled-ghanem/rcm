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
