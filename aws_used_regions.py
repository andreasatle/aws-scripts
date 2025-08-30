#!/usr/bin/env python3

"""
aws_used_regions.py

Discover which AWS regions are actually in use by scanning common regional services.

Checks these services per region:
- EC2 instances
- EBS volumes
- RDS DB instances
- Lambda functions
- EKS clusters
- ECS clusters
- DynamoDB tables
- ElastiCache clusters
- OpenSearch domains

Additionally scans S3 buckets globally and maps bucket locations to regions used by S3.

Usage examples:
  python3 aws_used_regions.py
  python3 aws_used_regions.py --profile myprofile
  python3 aws_used_regions.py --json

Requirements:
  - boto3 (pip install boto3)
  - Valid AWS credentials (env vars, config file, or --profile)
"""

import argparse
import json
import sys
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import boto3
import botocore
from botocore.config import Config

try:
    # Use tqdm if available; progress can be disabled via CLI flag
    from tqdm.auto import tqdm  # type: ignore
except Exception:  # pragma: no cover - optional dependency safety
    tqdm = None  # type: ignore


AWS_BOTO_CONFIG = Config(
    retries={"max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)


def create_session(profile: Optional[str]) -> boto3.session.Session:
    if profile:
        return boto3.session.Session(profile_name=profile)
    return boto3.session.Session()


def list_regions(session: boto3.session.Session) -> List[str]:
    """Return all standard AWS commercial regions for EC2.

    Uses boto3's knowledge of EC2 regions which aligns well with most regional services.
    """
    try:
        return session.get_available_regions("ec2")
    except Exception as error:  # pragma: no cover - defensive
        print(f"Failed to retrieve regions: {error}", file=sys.stderr)
        return []


def normalize_region_scopes(scopes: Optional[List[str]]) -> Tuple[Set[str], Dict[str, str]]:
    """Map user-friendly scope names to region code prefixes.

    Returns (prefixes, original_to_prefix_map).
    """
    if not scopes:
        return set(), {}

    alias_to_prefix = {
        "us": "us",
        "usa": "us",
        "na": "us",
        "eu": "eu",
        "europe": "eu",
        "ap": "ap",
        "asia": "ap",
        "me": "me",
        "middle-east": "me",
        "af": "af",
        "africa": "af",
        "sa": "sa",
        "south-america": "sa",
        "ca": "ca",
        "canada": "ca",
    }
    prefixes: Set[str] = set()
    mapping: Dict[str, str] = {}
    for scope in scopes:
        s = (scope or "").strip().lower()
        if s in alias_to_prefix:
            prefixes.add(alias_to_prefix[s])
            mapping[scope] = alias_to_prefix[s]
    return prefixes, mapping


def filter_regions_by_prefixes(regions: List[str], prefixes: Set[str]) -> List[str]:
    if not prefixes:
        return regions
    return [r for r in regions if any(r.startswith(f"{p}-") for p in prefixes)]


def region_has_ec2_instances(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_instances")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            for reservation in page.get("Reservations", []):
                if reservation.get("Instances"):
                    return True
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_ebs_volumes(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_volumes")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            if page.get("Volumes"):
                return True
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_rds_instances(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("rds", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_db_instances")
        for page in paginator.paginate():
            if page.get("DBInstances"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_lambda_functions(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("lambda", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_functions")
        for page in paginator.paginate():
            if page.get("Functions"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_eks_clusters(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("eks", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_clusters")
        for page in paginator.paginate():
            if page.get("clusters"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_ecs_clusters(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("ecs", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_clusters")
        for page in paginator.paginate():
            if page.get("clusterArns"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_dynamodb_tables(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("dynamodb", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_tables")
        for page in paginator.paginate():
            if page.get("TableNames"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_elasticache_clusters(session: boto3.session.Session, region: str) -> bool:
    try:
        client = session.client("elasticache", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_cache_clusters")
        for page in paginator.paginate():
            if page.get("CacheClusters"):
                return True
        return False
    except botocore.exceptions.UnknownServiceError:
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


def region_has_opensearch_domains(session: boto3.session.Session, region: str) -> bool:
    # Some environments might not have the opensearch client available; handle gracefully.
    try:
        client = session.client("opensearch", region_name=region, config=AWS_BOTO_CONFIG)
    except botocore.exceptions.UnknownServiceError:
        # Fallback to legacy 'es' if available
        try:
            client = session.client("es", region_name=region, config=AWS_BOTO_CONFIG)
        except botocore.exceptions.UnknownServiceError:
            return False

    try:
        response = client.list_domain_names()
        domain_names = response.get("DomainNames") or response.get("DomainNamesList")
        # DomainNames is typically a list of dicts {DomainName: str}
        if isinstance(domain_names, list) and len(domain_names) > 0:
            return True
        return False
    except botocore.exceptions.BotoCoreError:
        return False
    except botocore.exceptions.ClientError:
        return False


# Detailed listers (return a summary list of dicts per resource)

def list_ec2_instances(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    instances: List[Dict[str, Any]] = []
    try:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_instances")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            for reservation in page.get("Reservations", []):
                for instance in reservation.get("Instances", []) or []:
                    name_tag = None
                    for tag in instance.get("Tags", []) or []:
                        if tag.get("Key") == "Name":
                            name_tag = tag.get("Value")
                            break
                    instances.append(
                        {
                            "instance_id": instance.get("InstanceId"),
                            "state": (instance.get("State") or {}).get("Name"),
                            "type": instance.get("InstanceType"),
                            "name": name_tag,
                            "az": instance.get("Placement", {}).get("AvailabilityZone"),
                        }
                    )
    except Exception:
        return instances
    return instances


def list_ebs_volumes(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    volumes: List[Dict[str, Any]] = []
    try:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_volumes")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            for vol in page.get("Volumes", []) or []:
                volumes.append(
                    {
                        "volume_id": vol.get("VolumeId"),
                        "size_gb": vol.get("Size"),
                        "state": vol.get("State"),
                        "type": vol.get("VolumeType"),
                        "encrypted": vol.get("Encrypted"),
                        "az": vol.get("AvailabilityZone"),
                    }
                )
    except Exception:
        return volumes
    return volumes


def list_rds_instances(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    dbs: List[Dict[str, Any]] = []
    try:
        client = session.client("rds", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_db_instances")
        for page in paginator.paginate():
            for db in page.get("DBInstances", []) or []:
                dbs.append(
                    {
                        "identifier": db.get("DBInstanceIdentifier"),
                        "engine": db.get("Engine"),
                        "status": db.get("DBInstanceStatus"),
                        "class": db.get("DBInstanceClass"),
                        "multi_az": db.get("MultiAZ"),
                    }
                )
    except Exception:
        return dbs
    return dbs


def list_lambda_functions(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    functions: List[Dict[str, Any]] = []
    try:
        client = session.client("lambda", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_functions")
        for page in paginator.paginate():
            for fn in page.get("Functions", []) or []:
                functions.append(
                    {
                        "function_name": fn.get("FunctionName"),
                        "runtime": fn.get("Runtime"),
                        "last_modified": fn.get("LastModified"),
                    }
                )
    except Exception:
        return functions
    return functions


def list_eks_clusters(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    try:
        client = session.client("eks", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_clusters")
        for page in paginator.paginate():
            for name in page.get("clusters", []) or []:
                clusters.append({"name": name})
    except Exception:
        return clusters
    return clusters


def list_ecs_clusters(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    try:
        client = session.client("ecs", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_clusters")
        for page in paginator.paginate():
            for arn in page.get("clusterArns", []) or []:
                clusters.append({"arn": arn})
    except Exception:
        return clusters
    return clusters


def list_dynamodb_tables(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    tables: List[Dict[str, Any]] = []
    try:
        client = session.client("dynamodb", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_tables")
        for page in paginator.paginate():
            for name in page.get("TableNames", []) or []:
                tables.append({"name": name})
    except Exception:
        return tables
    return tables


def list_elasticache_clusters(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    try:
        client = session.client("elasticache", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_cache_clusters")
        for page in paginator.paginate():
            for cl in page.get("CacheClusters", []) or []:
                clusters.append(
                    {
                        "cluster_id": cl.get("CacheClusterId"),
                        "engine": cl.get("Engine"),
                        "node_type": cl.get("CacheNodeType"),
                        "num_nodes": cl.get("NumCacheNodes"),
                        "status": cl.get("CacheClusterStatus"),
                    }
                )
    except Exception:
        return clusters
    return clusters


def list_opensearch_domains(session: boto3.session.Session, region: str) -> List[Dict[str, Any]]:
    domains: List[Dict[str, Any]] = []
    # client selection mirrors the detection function
    try:
        client = session.client("opensearch", region_name=region, config=AWS_BOTO_CONFIG)
    except botocore.exceptions.UnknownServiceError:
        try:
            client = session.client("es", region_name=region, config=AWS_BOTO_CONFIG)
        except botocore.exceptions.UnknownServiceError:
            return domains
    try:
        response = client.list_domain_names()
        items = response.get("DomainNames") or response.get("DomainNamesList") or []
        for item in items:
            if isinstance(item, dict) and "DomainName" in item:
                domains.append({"name": item.get("DomainName")})
            elif isinstance(item, str):
                domains.append({"name": item})
    except Exception:
        return domains
    return domains


def _maybe_tqdm(
    iterable: Iterable,
    enabled: bool,
    desc: Optional[str] = None,
    total: Optional[int] = None,
    unit: Optional[str] = None,
):
    """Return a tqdm-wrapped iterable if enabled and tqdm is available, otherwise the original iterable."""
    if enabled and tqdm is not None:
        return tqdm(iterable, desc=desc, total=total, unit=unit, dynamic_ncols=True)
    return iterable


def map_s3_buckets_to_regions(
    session: boto3.session.Session, show_progress: bool = True
) -> Set[str]:
    """Return a set of regions used by S3 buckets in the account.

    Queries bucket locations and normalizes special values.
    """
    used_regions: Set[str] = set()
    try:
        s3 = session.client("s3", config=AWS_BOTO_CONFIG)
        buckets_resp = s3.list_buckets()
        buckets = buckets_resp.get("Buckets", [])
        for bucket in _maybe_tqdm(
            buckets, show_progress, desc="Scanning S3 buckets", total=len(buckets), unit="bucket"
        ):
            bucket_name = bucket.get("Name")
            if not bucket_name:
                continue
            try:
                loc_resp = s3.get_bucket_location(Bucket=bucket_name)
                location = loc_resp.get("LocationConstraint")
                # Normalize location per AWS quirks
                if location in (None, "", "us-east-1"):
                    used_regions.add("us-east-1")
                elif location == "EU":
                    used_regions.add("eu-west-1")
                else:
                    used_regions.add(str(location))
            except botocore.exceptions.ClientError:
                # Access denied or other per-bucket error; skip
                continue
            except botocore.exceptions.BotoCoreError:
                continue
    except botocore.exceptions.BotoCoreError:
        pass
    except botocore.exceptions.ClientError:
        pass
    return used_regions


def list_s3_buckets_with_regions(
    session: boto3.session.Session, show_progress: bool = True
) -> List[Dict[str, Any]]:
    buckets_out: List[Dict[str, Any]] = []
    try:
        s3 = session.client("s3", config=AWS_BOTO_CONFIG)
        buckets_resp = s3.list_buckets()
        buckets = buckets_resp.get("Buckets", [])
        for bucket in _maybe_tqdm(
            buckets, show_progress, desc="Describing S3 buckets", total=len(buckets), unit="bucket"
        ):
            name = bucket.get("Name")
            created = bucket.get("CreationDate")
            region: Optional[str] = None
            if name:
                try:
                    loc_resp = s3.get_bucket_location(Bucket=name)
                    location = loc_resp.get("LocationConstraint")
                    if location in (None, "", "us-east-1"):
                        region = "us-east-1"
                    elif location == "EU":
                        region = "eu-west-1"
                    else:
                        region = str(location)
                except Exception:
                    region = None
            buckets_out.append(
                {
                    "name": name,
                    "region": region,
                    "creation_date": created.isoformat() if isinstance(created, datetime) else str(created),
                }
            )
    except Exception:
        return buckets_out
    return buckets_out


def build_used_regions_map(
    session: boto3.session.Session, regions: List[str], show_progress: bool = True
) -> Dict[str, List[str]]:
    """Return a map of region -> list of services that have resources in that region."""
    region_to_services: Dict[str, List[str]] = {}

    checkers = [
        ("ec2_instances", region_has_ec2_instances),
        ("ebs_volumes", region_has_ebs_volumes),
        ("rds_instances", region_has_rds_instances),
        ("lambda_functions", region_has_lambda_functions),
        ("eks_clusters", region_has_eks_clusters),
        ("ecs_clusters", region_has_ecs_clusters),
        ("dynamodb_tables", region_has_dynamodb_tables),
        ("elasticache_clusters", region_has_elasticache_clusters),
        ("opensearch_domains", region_has_opensearch_domains),
    ]

    for region in _maybe_tqdm(regions, show_progress, desc="Scanning regions", total=len(regions), unit="region"):
        services_in_use: List[str] = []
        for service_name, checker in checkers:
            try:
                if checker(session, region):
                    services_in_use.append(service_name)
            except Exception:
                # Defensive: any unexpected error is treated as "no resources detected"
                continue
        if services_in_use:
            region_to_services[region] = services_in_use

    return region_to_services


def build_used_regions_details(
    session: boto3.session.Session, regions: List[str], show_progress: bool = True
) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Return a nested map: region -> service -> list of resource summaries."""
    region_to_details: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}

    listers = [
        ("ec2_instances", list_ec2_instances),
        ("ebs_volumes", list_ebs_volumes),
        ("rds_instances", list_rds_instances),
        ("lambda_functions", list_lambda_functions),
        ("eks_clusters", list_eks_clusters),
        ("ecs_clusters", list_ecs_clusters),
        ("dynamodb_tables", list_dynamodb_tables),
        ("elasticache_clusters", list_elasticache_clusters),
        ("opensearch_domains", list_opensearch_domains),
    ]

    for region in _maybe_tqdm(regions, show_progress, desc="Collecting details", total=len(regions), unit="region"):
        services_details: Dict[str, List[Dict[str, Any]]] = {}
        for service_name, lister in listers:
            try:
                items = lister(session, region)
                if items:
                    services_details[service_name] = items
            except Exception:
                continue
        if services_details:
            region_to_details[region] = services_details

    return region_to_details


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detect which AWS regions are used by scanning common services."
    )
    parser.add_argument(
        "--profile",
        dest="profile",
        default=None,
        help="AWS profile name to use (overrides default credentials)",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Output JSON instead of human-readable text",
    )
    parser.add_argument(
        "--no-progress",
        dest="no_progress",
        action="store_true",
        help="Disable progress bars",
    )
    parser.add_argument(
        "--details",
        dest="details",
        action="store_true",
        help="List resource summaries per region and service",
    )
    parser.add_argument(
        "--region-scope",
        dest="region_scopes",
        nargs="+",
        choices=[
            "us",
            "usa",
            "na",
            "eu",
            "europe",
            "ap",
            "asia",
            "me",
            "middle-east",
            "af",
            "africa",
            "sa",
            "south-america",
            "ca",
            "canada",
        ],
        help="Limit scanning to specific areas (e.g., us eu ap me af sa ca)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    session = create_session(args.profile)

    regions = list_regions(session)
    if not regions:
        print("No regions found or unable to query regions.", file=sys.stderr)
        return 2

    show_progress = not args.no_progress
    # Apply region scope filter to regional services
    scope_prefixes, _ = normalize_region_scopes(getattr(args, "region_scopes", None))
    scoped_regions = filter_regions_by_prefixes(regions, scope_prefixes)

    if args.details:
        region_to_details = build_used_regions_details(session, scoped_regions, show_progress=show_progress)
    else:
        region_to_services = build_used_regions_map(session, scoped_regions, show_progress=show_progress)

    # S3 is global; handled separately
    s3_regions = map_s3_buckets_to_regions(session, show_progress=show_progress)
    # Filter S3 outputs according to scope (if provided)
    s3_regions_filtered = set(filter_regions_by_prefixes(sorted(s3_regions), scope_prefixes)) if scope_prefixes else s3_regions
    s3_bucket_details_all = list_s3_buckets_with_regions(session, show_progress=show_progress) if args.details else []
    s3_bucket_details = [
        b
        for b in s3_bucket_details_all
        if not scope_prefixes or any(str(b.get("region", "")).startswith(f"{p}-") for p in scope_prefixes)
    ] if args.details else []

    used_regions: Set[str] = set((locals().get("region_to_services") or {}).keys()) | set(s3_regions_filtered) | set((locals().get("region_to_details") or {}).keys())

    if args.as_json:
        if args.details:
            result = {
                "used_regions": sorted(used_regions),
                "by_region": {k: {svc: items for svc, items in v.items()} for k, v in sorted((region_to_details or {}).items())},
                "s3": {
                    "regions": sorted(s3_regions_filtered),
                    "buckets": s3_bucket_details,
                },
            }
        else:
            result = {
                "used_regions": sorted(used_regions),
                "by_region": {k: sorted(v) for k, v in sorted((region_to_services or {}).items())},
                "s3_regions": sorted(s3_regions_filtered),
            }
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    # Human-readable output
    if not used_regions:
        print("No regions with resources were detected across the scanned services.")
        return 0

    if args.details:
        print("Resources detected by region and service:")
        for region in sorted(used_regions):
            print(f"\n{region}:")
            services = (locals().get("region_to_details") or {}).get(region, {})
            for service_name in sorted(services.keys()):
                print(f"  {service_name}:")
                items = services[service_name]
                # Print compact JSON per service for human readability
                for item in items:
                    print(f"    - {json.dumps(item, separators=(',', ':'), ensure_ascii=False)}")
            # S3 per region (filter from global list)
            region_buckets = [b for b in s3_bucket_details if b.get("region") == region]
            if region_buckets:
                print("  s3_buckets:")
                for b in region_buckets:
                    print(f"    - {json.dumps(b, separators=(',', ':'), ensure_ascii=False)}")
        return 0
    else:
        print("Regions with resources detected:")
        for region in sorted(used_regions):
            services = (locals().get("region_to_services") or {}).get(region, [])
            if services:
                print(f"- {region}: {', '.join(sorted(services))}")
            else:
                print(f"- {region}: s3_buckets")

    return 0


if __name__ == "__main__":
    sys.exit(main())


