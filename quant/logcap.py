"""极简日志封顶（10-29 Whale Bot 迁移时加入）。

各常驻进程的 stdout/stderr 都是 shell 用 `>> run/<name>.log` 以 O_APPEND 打开的。
每轮循环调用一次 rotate_own_stdout()：若 fd 1 指向的普通文件 ≥ max_bytes，
就把它复制成 <log>.1（覆盖旧的 .1），再把原文件原地截断为 0。
因为是 O_APPEND，截断后继续写会从新的文件末尾开始，无需重开 fd。
最多占用约 2×max_bytes。复制与截断之间写入的极少量行可能丢失（可接受，已在 docs/OPS.md 说明）。
不启动任何守护进程，不依赖 cron。
"""
import os, shutil, sys

DEFAULT_MAX_BYTES = 20 * 1024 * 1024


def rotate_file(path, max_bytes=DEFAULT_MAX_BYTES):
    if not path or not os.path.isfile(path):
        return False
    if os.path.getsize(path) < max_bytes:
        return False
    shutil.copyfile(path, path + ".1")
    os.truncate(path, 0)
    return True


def rotate_own_stdout(max_bytes=DEFAULT_MAX_BYTES):
    try:
        path = os.readlink("/proc/self/fd/1")
    except OSError:
        return False
    if not path.startswith("/"):
        return False
    try:
        sys.stdout.flush(); sys.stderr.flush()
        return rotate_file(path, max_bytes)
    except OSError:
        return False
