"""Dummy task adapter simulating a multi-step workflow for testing the dispatcher."""
from __future__ import annotations

import time
from tikauto.core.workers.context import JobContext
from tikauto.core.workers.models import LogLevel


def run_dummy_task(context: JobContext) -> None:
    """
    Simulates a 10-step automation workflow.
    Each step sleeps for 1 second while periodically checking pause and cancel flags.
    Emits structured progress events at each milestone.
    """
    total_steps = 10
    account_desc = f"{context.account_uid}"
    if context.account_username:
        account_desc += f" ({context.account_username})"

    context.emit_event(
        LogLevel.INFO,
        "TASK_INIT",
        f"Khởi tạo tác vụ Dummy Test cho tài khoản {account_desc}…",
        progress=0.0,
    )

    # Initial safety check
    context.check_point()
    time.sleep(0.3)

    for step in range(1, total_steps + 1):
        context.check_point()

        # Step start
        context.emit_event(
            LogLevel.DEBUG,
            f"STEP_{step}_START",
            f"[{account_desc}] Đang xử lý bước {step}/{total_steps}…",
        )

        # Sleep in 100ms slices to react quickly to pause/cancel requests
        elapsed = 0.0
        step_duration = 1.0
        while elapsed < step_duration:
            context.check_point()
            sleep_slice = min(0.1, step_duration - elapsed)
            time.sleep(sleep_slice)
            elapsed += sleep_slice

        # Step complete with progress calculation
        percent = round((step / total_steps) * 100.0, 1)
        context.emit_event(
            LogLevel.INFO,
            f"STEP_{step}_DONE",
            f"[{account_desc}] Hoàn thành bước {step}/{total_steps} ({percent}%)",
            progress=percent,
        )

    context.emit_event(
        LogLevel.INFO,
        "TASK_FINISHED",
        f"[{account_desc}] Toàn bộ quy trình Dummy Test đã hoàn tất thành công!",
        progress=100.0,
    )
