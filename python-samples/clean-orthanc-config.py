#!/usr/bin/env python3
"""
clean-orthanc-config.py

Takes an Orthanc configuration file (JSON, possibly with C-style comments
and trailing commas) and removes every entry whose value is identical to
the default value found in the official Orthanc default configuration
files. The remaining entries are the ones you actually customized.

Default configuration files (downloaded once and cached in /tmp):
  - Orthanc core defaults (Configuration.json + AdvancedConfiguration.json)
  - Orthanc Explorer 2 plugin defaults
Other plugins defaults are hardcoded in the script itself.

Usage:
  python3 clean-orthanc-config.py <orthanc-config.json> [-o output.json] [--refresh]
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.request

CACHE_DIR = "/tmp"
CACHE_MAX_AGE = 7 * 24 * 3600  # re-download after one week

DEFAULT_SOURCES = {
    "orthanc-configuration.json":
        "https://orthanc.uclouvain.be/hg/orthanc/raw-file/default/OrthancServer/Resources/Configuration.json",
    "orthanc-advanced-configuration.json":
        "https://orthanc.uclouvain.be/hg/orthanc/raw-file/default/OrthancServer/Resources/AdvancedConfiguration.json",
    "orthanc-explorer-2.json":
        "https://raw.githubusercontent.com/orthanc-server/orthanc-explorer-2/refs/heads/master/Plugin/DefaultConfiguration.json",
}


# for plugins that do not have a default configuration file available
DEFAULT_PLUGINS = [
    """
    {
        "PostgreSQL": {
            "EnableIndex": false,
            "EnableStorage": false,
            "Host": "localhost",
            "Port": 5432,
            "Database": "orthanc",
            "Username": "orthanc",
            "Password": "orthanc",
            "Lock": true,
            "EnableSsl": false,
            "MaximumConnectionRetries": 10,
            "ConnectionRetryInterval": 5,
            "IndexConnectionsCount": 50,
            "TransactionMode": "ReadCommitted",
            "EnableVerboseLogs": false,
            "HousekeepingInterval": 1,
            "AllowInconsistentChildCounts": false,
            "UseDynamicConnectionPool": false,
            "Schema": "public",
            "ApplicationName": ""
        }
    }
    """,
]


# Sentinel characters (private use area) used to temporarily quote
# ${ENV_VAR} placeholders so that the file parses as JSON.
ENV_OPEN = "\ue000"
ENV_CLOSE = "\ue001"

# Matches, alternatively: // comments, /* */ comments, quoted strings
# (so that placeholders inside strings are left alone) and unquoted
# ${ENV_VAR} placeholders, which Orthanc substitutes at startup but
# which are not valid JSON on their own.
JSONC_PATTERN = re.compile(
    r'//.*?$|/\*.*?\*/|\'(?:\\.|[^\\\'])*\'|"(?:\\.|[^\\"])*"'
    r'|\$\{[A-Za-z_][A-Za-z0-9_]*\}',
    re.DOTALL | re.MULTILINE
)


def parse_jsonc(text: str):
    def replacer(match):
        s = match.group(0)
        if s.startswith('/'):
            return " " # note: a space and not an empty string
        if s.startswith('${'):
            # Quote the env placeholder so the JSON parses; the sentinel
            # is converted back to a raw ${...} on output.
            return f'"{ENV_OPEN}ENV:{s[2:-1]}{ENV_CLOSE}"'
        return s
    cleaned_text = re.sub(JSONC_PATTERN, replacer, text)
    # Remove trailing commas (",]" or ",}" possibly separated by whitespace)
    cleaned_text = re.sub(r",\s*([\]}])", r"\1", cleaned_text)
    return json.loads(cleaned_text)


def restore_env_placeholders(json_text: str) -> str:
    """Convert sentinel-quoted env placeholders back to raw ${VAR} tokens."""
    return re.sub(
        f'"{ENV_OPEN}ENV:([^"]*){ENV_CLOSE}"',
        lambda m: "${" + m.group(1) + "}",
        json_text)


def load_defaults(refresh=False):
    """Download (or reuse from /tmp cache) the default configuration files."""
    defaults = {}
    for filename, url in DEFAULT_SOURCES.items():
        path = os.path.join(CACHE_DIR, filename)
        needs_download = refresh or not os.path.exists(path)
        if not needs_download:
            age = time.time() - os.path.getmtime(path)
            if age > CACHE_MAX_AGE:
                needs_download = True
        if needs_download:
            print(f"Downloading {url} ...", file=sys.stderr)
            try:
                with urllib.request.urlopen(url, timeout=30) as response:
                    content = response.read().decode("utf-8")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
            except Exception as e:
                if os.path.exists(path):
                    print(f"Warning: download failed ({e}), using cached {path}",
                          file=sys.stderr)
                else:
                    raise
        with open(path, encoding="utf-8") as f:
            defaults.update(parse_jsonc(f.read()))

    for default_plugin_config in DEFAULT_PLUGINS:
        defaults.update(parse_jsonc(default_plugin_config))

    return defaults


def clean(config, defaults):
    """Recursively remove entries from config that equal the defaults.

    Returns the cleaned config, or None if everything was removed.
    """
    if isinstance(config, dict) and isinstance(defaults, dict):
        result = {}
        for key, value in config.items():
            if key in defaults:
                cleaned = clean(value, defaults[key])
                # Drop the key if the whole subtree matched the default
                if cleaned is not None:
                    result[key] = cleaned
            else:
                result[key] = value
        return result if result else None
    if config == defaults:
        return None
    return config


def main():
    parser = argparse.ArgumentParser(
        description="Remove Orthanc configuration entries identical to "
                    "the default configurations.")
    parser.add_argument("config", help="Orthanc configuration file to clean (JSON or JSONC)")
    parser.add_argument("-o", "--output",
                        help="output file (default: stdout)")
    parser.add_argument("--refresh", action="store_true",
                        help="force re-download of the default configuration files")
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as f:
        config = parse_jsonc(f.read())

    defaults = load_defaults(refresh=args.refresh)
    cleaned = clean(config, defaults) or {}

    output = restore_env_placeholders(json.dumps(cleaned, indent=2, ensure_ascii=False))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output + "\n")
        print(f"Cleaned configuration written to {args.output}", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
