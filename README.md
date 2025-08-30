## Overview

Discover which AWS regions your account is using by scanning common services across all regions. Includes optional detailed output and progress bars.

## Requirements

- Python 3.12+
- AWS credentials configured (environment variables or `~/.aws/credentials`)

## Setup

```bash
cd /Users/andreasatle/Projects/AWS-scripts
uv sync
. .venv/bin/activate
```

This installs runtime dependencies (`boto3`, `tqdm`) and creates a local virtual environment.

## Usage

Run the installed console script:

```bash
aws-used-regions --profile myprofile
```

Or run the module directly:

```bash
python aws_used_regions.py --profile myprofile
```

Common flags:

- **--profile**: AWS profile to use.
- **--json**: Output results as JSON.
- **--details**: List resource summaries per service and region (slower/more API calls).
- **--no-progress**: Disable progress bars.
- **--region-scope**: Limit scan to areas (one or more): `us`, `eu`, `ap`, `me`, `af`, `sa`, `ca` (aliases supported: `usa`, `na`, `europe`, `asia`, `middle-east`, `africa`, `south-america`, `canada`).

Examples:

```bash
# Human-readable summary
aws-used-regions --profile myprofile

# JSON summary
aws-used-regions --json

# Detailed per-resource output
aws-used-regions --details

# Detailed JSON without progress bars
aws-used-regions --json --details --no-progress

# Limit scan to US and EU regions only
aws-used-regions --region-scope us eu --details

## Cleanup selected resources (dry-run by default)

A helper script `aws_cleanup.py` can delete selected resources. It is conservative and requires explicit flags.

Supported services:

- s3_buckets (empties bucket, then deletes)
- ebs_volumes (state must be 'available')
- lambda_functions
- dynamodb_tables
- ecs_clusters (must be empty)
- ec2_instances (TERMINATION; requires --allow-instance-termination)

Safety defaults:

- Dry-run unless you pass both `--apply` and `--yes`.
- Use `--region-scope` to limit geography and `--name-contains`/`--id`/`--prefix` to target.

Examples:

```bash
# Dry-run: show what would be removed
aws-cleanup --services s3_buckets,ebs_volumes --region-scope us

# Actually delete S3 buckets in US whose name starts with 'elasticbeanstalk-'
aws-cleanup --services s3_buckets --region-scope us --prefix elasticbeanstalk- --apply --yes

# Delete available EBS volumes in EU that contain 'testing' in the ID/name
aws-cleanup --services ebs_volumes --region-scope eu --name-contains testing --apply --yes

# Terminate EC2 instances (dangerous) matching name fragment, requires explicit flag
aws-cleanup --services ec2_instances --region-scope us --name-contains demo --allow-instance-termination --apply --yes
```
```

## What is scanned

Regional services:

- EC2 instances
- EBS volumes
- RDS instances
- Lambda functions
- EKS clusters
- ECS clusters
- DynamoDB tables
- ElastiCache clusters
- OpenSearch (or legacy ES) domains

Global S3:

- Maps S3 buckets to their bucket locations to infer used regions.

## Output

- Without `--details`, shows regions with detected resources and which services are present there (S3-only regions are marked accordingly).
- With `--details`, prints per-resource summaries for each service in each region and includes S3 bucket details.

## Notes

- The scan can take time depending on the number of regions and resources. Use `--no-progress` to disable progress bars (useful for logs/CI).
- Errors for unsupported services/permissions are ignored per region to keep the scan resilient.

