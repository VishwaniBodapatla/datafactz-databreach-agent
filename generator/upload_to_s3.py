"""upload_to_s3.py — put a generated corpus into S3 (no AWS CLI needed).

Reads these from your .env (this folder or any parent folder):
    AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION,
    S3_BUCKET_NAME_CORPUS, S3_PREFIX (default "corpus/")

Usage (from the generator folder):
    python upload_to_s3.py out_full --dry-run      # show what WOULD happen, change nothing
    python upload_to_s3.py out_full --clear        # delete everything under S3_PREFIX, then upload
    python upload_to_s3.py out_full                # upload only (overwrites same-named files)
    python upload_to_s3.py out_full --manifest     # also upload the answer key to "manifest/"

Install once:  pip install boto3 python-dotenv
"""

import argparse
import os
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from dotenv import find_dotenv, load_dotenv


def main() -> int:
    ap = argparse.ArgumentParser(description="Upload a generated corpus to S3")
    ap.add_argument("out", type=Path, help="generator output folder, e.g. out_full")
    ap.add_argument("--clear", action="store_true", help="delete everything under S3_PREFIX first")
    ap.add_argument("--manifest", action="store_true", help="also upload manifest/ to the 'manifest/' prefix")
    ap.add_argument("--dry-run", action="store_true", help="only print what would happen")
    ap.add_argument("--yes", action="store_true", help="skip the 'are you sure' question for --clear")
    args = ap.parse_args()

    env_file = find_dotenv(usecwd=True) or find_dotenv()
    if not env_file:
        print("No .env file found in this folder or any parent folder.")
        return 1
    load_dotenv(env_file)
    print(f"Using settings from {env_file}")

    bucket_name = os.environ["S3_BUCKET_NAME_CORPUS"]
    prefix = os.environ.get("S3_PREFIX", "corpus/")
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    region = os.environ.get("AWS_DEFAULT_REGION", "").split("#")[0].strip() or None

    corpus_dir = args.out / "corpus"
    if not corpus_dir.is_dir():
        print(f"{corpus_dir} does not exist. Run the generator first.")
        return 1

    bucket = boto3.resource("s3", region_name=region).Bucket(bucket_name)

    # ---- 1. clear ---------------------------------------------------------------
    if args.clear:
        if not prefix:
            print("S3_PREFIX is empty: refusing to clear the WHOLE bucket. Set S3_PREFIX in .env.")
            return 1
        try:
            existing = list(bucket.objects.filter(Prefix=prefix))
        except ClientError as e:
            print(f"Could not list s3://{bucket_name}/{prefix}: {e}")
            print("Your credentials probably lack s3:ListBucket on this bucket.")
            return 1
        print(f"{len(existing)} files under s3://{bucket_name}/{prefix} would be deleted.")
        if args.dry_run:
            for obj in existing[:10]:
                print("  would delete:", obj.key)
        elif existing:
            if not args.yes and input("Delete them permanently? Type 'yes': ").strip() != "yes":
                print("Cancelled. Nothing was deleted or uploaded.")
                return 1
            bucket.objects.filter(Prefix=prefix).delete()   # deletes in batches of 1000
            print(f"Deleted {len(existing)} files.")

    # ---- 2. upload --------------------------------------------------------------
    jobs = [(corpus_dir, prefix)]
    if args.manifest:
        jobs.append((args.out / "manifest", "manifest/"))

    for local_root, key_prefix in jobs:
        files = sorted(p for p in local_root.rglob("*") if p.is_file())
        print(f"{len(files)} files from {local_root} -> s3://{bucket_name}/{key_prefix}")
        for n, path in enumerate(files, 1):
            key = key_prefix + path.relative_to(local_root).as_posix()   # forward slashes on Windows too
            if args.dry_run:
                if n <= 10:
                    print("  would upload:", key)
                continue
            bucket.upload_file(str(path), key)
            if n % 50 == 0 or n == len(files):
                print(f"  uploaded {n}/{len(files)}")

    print("DRY RUN: nothing was changed." if args.dry_run else "Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
