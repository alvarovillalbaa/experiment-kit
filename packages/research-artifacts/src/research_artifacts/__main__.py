"""Copy a local artifact into a verified content-addressed cache."""

import argparse
import json
import sys

from . import ArtifactError, ArtifactRef, materialize_local


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="local artifact file")
    parser.add_argument("--cache-dir", required=True, help="existing cache directory")
    parser.add_argument("--sha256", required=True, help="expected lowercase content digest")
    parser.add_argument("--size-bytes", type=int, help="expected byte length")
    parser.add_argument("--max-bytes", type=int, required=True, help="maximum artifact length")
    args = parser.parse_args(argv)
    try:
        reference = ArtifactRef(args.sha256, args.size_bytes)
        receipt = materialize_local(args.source, args.cache_dir, reference, max_bytes=args.max_bytes)
    except (ArtifactError, OSError, NotImplementedError) as error:
        print(f"research-artifacts: {error}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
