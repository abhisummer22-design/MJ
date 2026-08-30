"""Deterministic ranking and filtering algorithms for process monitoring."""

from mj.tools.system.processes.models import ProcessInfo, ProcessSortBy


def rank_processes(
    processes: list[ProcessInfo],
    sort_by: ProcessSortBy | str = ProcessSortBy.CPU,
    limit: int | None = None,
) -> list[ProcessInfo]:
    """Sort process list deterministically according to chosen criterion.
    
    Tie-breaking ensures reproducible ordering.
    """
    sort_key = sort_by.value if isinstance(sort_by, ProcessSortBy) else str(sort_by).lower()

    if sort_key == ProcessSortBy.CPU.value:
        # Descending CPU, descending Memory, ascending PID
        sorted_list = sorted(
            processes,
            key=lambda p: (-p.cpu_percent, -p.memory_bytes, p.pid),
        )
    elif sort_key == ProcessSortBy.MEMORY.value:
        # Descending Memory, descending CPU, ascending PID
        sorted_list = sorted(
            processes,
            key=lambda p: (-p.memory_bytes, -p.cpu_percent, p.pid),
        )
    elif sort_key == ProcessSortBy.NAME.value:
        # Alphabetical Name, ascending PID
        sorted_list = sorted(
            processes,
            key=lambda p: (p.name.lower(), p.pid),
        )
    elif sort_key == ProcessSortBy.PID.value:
        # Ascending PID
        sorted_list = sorted(
            processes,
            key=lambda p: p.pid,
        )
    else:
        sorted_list = sorted(
            processes,
            key=lambda p: (-p.cpu_percent, -p.memory_bytes, p.pid),
        )

    if limit is not None and limit > 0:
        return sorted_list[:limit]
    return sorted_list


def filter_processes(
    processes: list[ProcessInfo],
    query: str | None = None,
    pid: int | None = None,
) -> list[ProcessInfo]:
    """Filter processes by query string (name/exe) and/or PID with conservative matching.
    
    Matching hierarchy:
    1. Exact PID match (if specified)
    2. Exact name match (case-insensitive)
    3. Name without/with .exe match
    4. Substring in process name
    """
    if pid is not None:
        return [p for p in processes if p.pid == pid]

    if not query or not query.strip():
        return list(processes)

    q = query.strip().lower()
    q_no_exe = q[:-4] if q.endswith(".exe") else q

    matches: list[tuple[int, ProcessInfo]] = []

    for proc in processes:
        p_name = proc.name.lower()
        p_name_no_exe = p_name[:-4] if p_name.endswith(".exe") else p_name

        # Priority 1: Exact name match
        if p_name == q:
            matches.append((1, proc))
        # Priority 2: Exact stem match (e.g. 'chrome' == 'chrome.exe' stem)
        elif p_name_no_exe == q_no_exe:
            matches.append((2, proc))
        # Priority 3: Prefix match
        elif p_name.startswith(q) or p_name_no_exe.startswith(q_no_exe):
            matches.append((3, proc))
        # Priority 4: Conservative substring match
        elif q_no_exe in p_name_no_exe:
            matches.append((4, proc))

    # Sort matches by priority tier, then by CPU usage descending
    matches.sort(key=lambda item: (item[0], -item[1].cpu_percent, -item[1].memory_bytes, item[1].pid))
    return [item[1] for item in matches]
