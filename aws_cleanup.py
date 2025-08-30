#!/usr/bin/env python3

"""
aws_cleanup.py

Safely clean up selected AWS resources with a dry-run by default.

Supported services (opt-in via --services):
  - s3_buckets (empties bucket objects and then deletes the bucket)
  - ebs_volumes (only volumes in 'available' state)
  - lambda_functions
  - dynamodb_tables
  - ecs_clusters (must be empty; default cluster may not be deletable)
  - ec2_instances (TERMINATION - requires --allow-instance-termination)

Dangerous services can be added later behind extra flags:
  - rds_instances, eks_clusters, elasticache_clusters, opensearch_domains

Safety:
  - Dry run by default. Requires both --apply and --yes to perform deletions.
  - Region scope can be limited via --region-scope (e.g., us eu ap ...).
  - Optional name filters for safer targeting.

Examples:
  python3 aws_cleanup.py --services s3_buckets --region-scope us --apply --yes
  aws-cleanup --services ebs_volumes,lambda_functions --region-scope eu --name-contains beanstalk
  aws-cleanup --services ec2_instances --allow-instance-termination --apply --yes
"""

import argparse
import sys
from typing import Dict, Iterable, List, Optional, Set, Tuple

import boto3
import botocore
from botocore.config import Config

try:
    from tqdm.auto import tqdm  # type: ignore
except Exception:  # pragma: no cover
    tqdm = None  # type: ignore


AWS_BOTO_CONFIG = Config(
    retries={"max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=30,
)


def _maybe_tqdm(
    iterable: Iterable,
    enabled: bool,
    desc: Optional[str] = None,
    total: Optional[int] = None,
    unit: Optional[str] = None,
):
    if enabled and tqdm is not None:
        return tqdm(iterable, desc=desc, total=total, unit=unit, dynamic_ncols=True)
    return iterable


def create_session(profile: Optional[str]) -> boto3.session.Session:
    if profile:
        return boto3.session.Session(profile_name=profile)
    return boto3.session.Session()


def list_regions(session: boto3.session.Session) -> List[str]:
    try:
        return session.get_available_regions("ec2")
    except Exception:
        return []


def normalize_region_scopes(scopes: Optional[List[str]]) -> Tuple[Set[str], Dict[str, str]]:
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


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cleanup selected AWS resources (dry-run by default)")
    parser.add_argument("--profile", dest="profile", default=None, help="AWS profile name to use")
    parser.add_argument(
        "--services",
        dest="services",
        default="",
        help="Comma-separated services to clean: s3_buckets,ebs_volumes,lambda_functions,dynamodb_tables,ecs_clusters,ec2_instances",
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
    parser.add_argument("--name-contains", dest="name_contains", default=None, help="Only delete resources whose name contains this string")
    parser.add_argument("--prefix", dest="prefix", default=None, help="Only delete S3 buckets with this name prefix")
    parser.add_argument("--id", dest="id_exact", default=None, help="Only delete resource with this exact id/name (service-specific)")
    parser.add_argument("--no-progress", dest="no_progress", action="store_true", help="Disable progress bars")
    parser.add_argument("--apply", dest="apply", action="store_true", help="Actually perform deletions (otherwise dry-run)")
    parser.add_argument("--yes", dest="assume_yes", action="store_true", help="Assume yes; do not prompt for confirmation")
    parser.add_argument(
        "--allow-instance-termination",
        dest="allow_instance_termination",
        action="store_true",
        help="Allow terminating EC2 instances when ec2_instances service is selected",
    )
    return parser.parse_args(argv)


def should_delete(name_or_id: Optional[str], args: argparse.Namespace) -> bool:
    if args.id_exact and name_or_id and name_or_id == args.id_exact:
        return True
    if args.name_contains and name_or_id and args.name_contains in name_or_id:
        return True
    if args.id_exact or args.name_contains:
        return False
    return True


def empty_and_delete_bucket(s3, bucket_name: str, show_progress: bool) -> None:
    # Try versions API first; fall back to list_objects_v2 if needed
    try:
        paginator = s3.get_paginator("list_object_versions")
        to_delete: List[Dict[str, str]] = []
        for page in paginator.paginate(Bucket=bucket_name, PaginationConfig={"PageSize": 1000}):
            for ver in page.get("Versions", []) or []:
                to_delete.append({"Key": ver.get("Key"), "VersionId": ver.get("VersionId")})
            for marker in page.get("DeleteMarkers", []) or []:
                to_delete.append({"Key": marker.get("Key"), "VersionId": marker.get("VersionId")})
            while len(to_delete) >= 1000:
                batch, to_delete = to_delete[:1000], to_delete[1000:]
                s3.delete_objects(Bucket=bucket_name, Delete={"Objects": batch, "Quiet": True})
        if to_delete:
            s3.delete_objects(Bucket=bucket_name, Delete={"Objects": to_delete, "Quiet": True})
    except botocore.exceptions.ClientError:
        # Non-versioned or access denied; best effort with list_objects_v2
        paginator = s3.get_paginator("list_objects_v2")
        keys: List[Dict[str, str]] = []
        for page in paginator.paginate(Bucket=bucket_name, PaginationConfig={"PageSize": 1000}):
            for obj in page.get("Contents", []) or []:
                keys.append({"Key": obj.get("Key")})
            while len(keys) >= 1000:
                batch, keys = keys[:1000], keys[1000:]
                s3.delete_objects(Bucket=bucket_name, Delete={"Objects": batch, "Quiet": True})
        if keys:
            s3.delete_objects(Bucket=bucket_name, Delete={"Objects": keys, "Quiet": True})

    # Finally delete the bucket
    s3.delete_bucket(Bucket=bucket_name)


def cleanup_s3_buckets(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    s3 = session.client("s3", config=AWS_BOTO_CONFIG)
    buckets = s3.list_buckets().get("Buckets", [])
    show_progress = not args.no_progress

    for bucket in _maybe_tqdm(buckets, show_progress, desc="S3 buckets", total=len(buckets), unit="bucket"):
        name = bucket.get("Name")
        if args.prefix and name and not name.startswith(args.prefix):
            continue
        # Resolve region
        try:
            loc = s3.get_bucket_location(Bucket=name)
            location = loc.get("LocationConstraint")
            region = "us-east-1" if location in (None, "", "us-east-1") else ("eu-west-1" if location == "EU" else str(location))
        except Exception:
            region = None
        if regions and region not in regions:
            continue
        if not should_delete(name, args):
            continue

        if not args.apply:
            print(f"DRY-RUN s3_buckets delete: {name} (region={region})")
            continue
        if args.apply and not args.assume_yes:
            print(f"Skipping delete without --yes: s3_bucket {name}")
            continue
        try:
            empty_and_delete_bucket(s3, name, show_progress)
            print(f"Deleted s3_bucket: {name}")
        except Exception as e:
            print(f"Failed to delete s3_bucket {name}: {e}")


def cleanup_ebs_volumes(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    for region in regions:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_volumes")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            for vol in page.get("Volumes", []) or []:
                volume_id = vol.get("VolumeId")
                state = vol.get("State")
                if state != "available":
                    continue
                if not should_delete(volume_id, args):
                    continue
                if not args.apply:
                    print(f"DRY-RUN ebs_volumes delete: {volume_id} (region={region})")
                    continue
                if args.apply and not args.assume_yes:
                    print(f"Skipping delete without --yes: ebs_volume {volume_id}")
                    continue
                try:
                    client.delete_volume(VolumeId=volume_id)
                    print(f"Deleted ebs_volume: {volume_id} (region={region})")
                except Exception as e:
                    print(f"Failed to delete ebs_volume {volume_id} (region={region}): {e}")


def cleanup_lambda_functions(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    for region in regions:
        client = session.client("lambda", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_functions")
        for page in paginator.paginate():
            for fn in page.get("Functions", []) or []:
                name = fn.get("FunctionName")
                if not should_delete(name, args):
                    continue
                if not args.apply:
                    print(f"DRY-RUN lambda_functions delete: {name} (region={region})")
                    continue
                if args.apply and not args.assume_yes:
                    print(f"Skipping delete without --yes: lambda_function {name}")
                    continue
                try:
                    client.delete_function(FunctionName=name)
                    print(f"Deleted lambda_function: {name} (region={region})")
                except Exception as e:
                    print(f"Failed to delete lambda_function {name} (region={region}): {e}")


def cleanup_dynamodb_tables(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    for region in regions:
        client = session.client("dynamodb", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_tables")
        for page in paginator.paginate():
            for table_name in page.get("TableNames", []) or []:
                if not should_delete(table_name, args):
                    continue
                if not args.apply:
                    print(f"DRY-RUN dynamodb_tables delete: {table_name} (region={region})")
                    continue
                if args.apply and not args.assume_yes:
                    print(f"Skipping delete without --yes: dynamodb_table {table_name}")
                    continue
                try:
                    client.delete_table(TableName=table_name)
                    print(f"Deleted dynamodb_table: {table_name} (region={region})")
                except Exception as e:
                    print(f"Failed to delete dynamodb_table {table_name} (region={region}): {e}")


def cleanup_ecs_clusters(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    for region in regions:
        client = session.client("ecs", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("list_clusters")
        for page in paginator.paginate():
            for cluster_arn in page.get("clusterArns", []) or []:
                name_or_id = cluster_arn.split("/")[-1]
                if not should_delete(name_or_id, args):
                    continue
                if not args.apply:
                    print(f"DRY-RUN ecs_clusters delete: {cluster_arn} (region={region})")
                    continue
                if args.apply and not args.assume_yes:
                    print(f"Skipping delete without --yes: ecs_cluster {cluster_arn}")
                    continue
                try:
                    client.delete_cluster(cluster=cluster_arn)
                    print(f"Deleted ecs_cluster: {cluster_arn} (region={region})")
                except Exception as e:
                    print(f"Failed to delete ecs_cluster {cluster_arn} (region={region}): {e}")


def cleanup_ec2_instances(session: boto3.session.Session, regions: List[str], args: argparse.Namespace) -> None:
    if not args.allow_instance_termination:
        print("Skipping ec2_instances: --allow-instance-termination not specified")
        return
    for region in regions:
        client = session.client("ec2", region_name=region, config=AWS_BOTO_CONFIG)
        paginator = client.get_paginator("describe_instances")
        for page in paginator.paginate(PaginationConfig={"PageSize": 50}):
            for reservation in page.get("Reservations", []) or []:
                for instance in reservation.get("Instances", []) or []:
                    instance_id = instance.get("InstanceId")
                    # Try to find Name tag
                    name_tag = None
                    for tag in instance.get("Tags", []) or []:
                        if tag.get("Key") == "Name":
                            name_tag = tag.get("Value")
                            break
                    target_key = args.id_exact or args.name_contains
                    name_or_id = instance_id
                    # Filtering
                    if args.id_exact and instance_id != args.id_exact and name_tag != args.id_exact:
                        continue
                    if args.name_contains and (not name_tag or args.name_contains not in name_tag):
                        continue
                    if not args.apply:
                        print(f"DRY-RUN ec2_instances terminate: {instance_id} (name={name_tag}, region={region})")
                        continue
                    if args.apply and not args.assume_yes:
                        print(f"Skipping terminate without --yes: ec2_instance {instance_id}")
                        continue
                    try:
                        client.terminate_instances(InstanceIds=[instance_id])
                        print(f"Terminated ec2_instance: {instance_id} (region={region})")
                    except Exception as e:
                        print(f"Failed to terminate ec2_instance {instance_id} (region={region}): {e}")


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    session = create_session(args.profile)

    all_regions = list_regions(session)
    if not all_regions:
        print("No regions found or unable to query regions.")
        return 2
    prefixes, _ = normalize_region_scopes(getattr(args, "region_scopes", None))
    regions = filter_regions_by_prefixes(all_regions, prefixes)

    services_raw = [s.strip() for s in (args.services or "").split(",") if s.strip()]
    supported = {
        "s3_buckets": cleanup_s3_buckets,
        "ebs_volumes": cleanup_ebs_volumes,
        "lambda_functions": cleanup_lambda_functions,
        "dynamodb_tables": cleanup_dynamodb_tables,
        "ecs_clusters": cleanup_ecs_clusters,
        "ec2_instances": cleanup_ec2_instances,
    }
    unknown = [s for s in services_raw if s not in supported]
    if unknown:
        print(f"Unsupported services requested (ignored): {', '.join(unknown)}")
    services = [s for s in services_raw if s in supported]
    if not services:
        print("No services specified. Use --services with one or more of: " + ", ".join(supported.keys()))
        return 1

    if args.apply and not args.assume_yes:
        print("--apply was specified without --yes; actions will be skipped per resource. Use both to actually delete.")

    for service in services:
        try:
            supported[service](session, regions, args)
        except Exception as e:
            print(f"Cleanup for {service} failed: {e}")

    return 0


if __name__ == "__main__":
    sys.exit(main())


