# High-Reasoning Hard Algorithm (`reasoning_effort="high"`)

- Problem: Trapping Rain Water II (LeetCode 407, 2D Min-Heap BFS, `O(mn log(mn))`)
- Output: **`1478` tokens** (full chain-of-thought + final code) in **`3.61s`** (**`409.8 tok/s`**, draft accept `74.6%`)
- Automated Verification: **104 / 104 test cases PASSED** (4 edge cases + 100 randomized 2D grids)

## Final Verified Code

```python
import heapq
from typing import List


def trap_rain_water(heightMap: list[list[int]]) -> int:
    """
    LeetCode 407 - Trapping Rain Water II.

    Uses a min-heap seeded with all border cells (the only cells that can
    never trap water), then expands inward, always processing the cell with
    the lowest boundary height. Time: O(mn log(mn)), Space: O(mn).
    """
    if not heightMap or not heightMap[0]:
        return 0

    m, n = len(heightMap), len(heightMap[0])
    if m < 3 or n < 3:          # no interior cell can trap water
        return 0

    visited = [[False] * n for _ in range(m)]
    heap: List[tuple[int, int, int]] = []

    # Seed the heap with the entire border (top & bottom rows, then left & right cols).
    for j in range(n):
        for i in (0, m - 1):
            if not visited[i][j]:
                visited[i][j] = True
                heap.append((heightMap[i][j], i, j))

    for i in range(m):
        for j in (0, n - 1):
            if not visited[i][j]:
                visited[i][j] = True
                heap.append((heightMap[i][j], i, j))

    heapq.heapify(heap)

    water = 0
    directions = ((1, 0), (-1, 0), (0, 1), (0, -1))

    while heap:
        h, i, j = heapq.heappop(heap)
        for di, dj in directions:
            ni, nj = i + di, j + dj
            if 0 <= ni < m and 0 <= nj < n and not visited[ni][nj]:
                visited[ni][nj] = True
                cur = heightMap[ni][nj]
                water += max(0, h - cur)
                # Water level above this neighbor can never drop below h.
                heapq.heappush(heap, (h if h > cur else cur, ni, nj))

    return water
```
