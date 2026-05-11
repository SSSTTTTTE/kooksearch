from dataclasses import dataclass
from typing import Literal, Optional


TaskStatus = Literal[
    "queued",
    "running",
    "success",
    "partial_success",
    "unauthorized",
    "rate_limited",
    "failed",
    "cancelled",
    "paused",
]


@dataclass(frozen=True)
class DashboardTask:
    task_id: str
    guild_id: str
    guild_name: str
    keyword: str
    amount: int
    status: TaskStatus
    progress: Optional[int]
    created_at: str
    error_message: Optional[str] = None
    progress_label: Optional[str] = None
    downloaded_count: int = 0
    found_count: int = 0


DEMO_TASKS: tuple[DashboardTask, ...] = (
    DashboardTask("#1024", "123456789012345678", "987654321098765432", "壁纸", 200, "running", 68, "2024-05-21 15:30:22"),
    DashboardTask("#1023", "222222222222222222", "333333333333333333", "原神", 150, "queued", None, "2024-05-21 15:28:11"),
    DashboardTask("#1022", "444444444444444444", "555555555555555555", "插画", 300, "success", 100, "2024-05-21 15:23:45"),
    DashboardTask("#1021", "666666666666666666", "777777777777777777", "写真", 100, "unauthorized", None, "2024-05-21 15:20:03"),
    DashboardTask("#1020", "888888888888888888", "999999999999999999", "游戏截图", 120, "rate_limited", None, "2024-05-21 15:18:59"),
)
