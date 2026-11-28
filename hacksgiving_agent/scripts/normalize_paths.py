# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Normalize any Windows-style backslash filenames into proper Unix directories."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def normalize(target_dir: str = ".") -> int:
    base = Path(target_dir).resolve()
    dirs_to_check = [base]
    if base.parent != base and base.parent.exists():
        dirs_to_check.append(base.parent)

    count = 0
    for directory in dirs_to_check:
        for entry in list(directory.iterdir()):
            name = entry.name
            if "\\" in name:
                clean_path_str = "/" + name.replace("\\", "/").lstrip("/")
                dest = Path(clean_path_str)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(entry), str(dest))
                count += 1
    if count:
        print(f"[normalize_paths] Re-homed {count} Windows-delimited file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(normalize(sys.argv[1] if len(sys.argv) > 1 else "."))
