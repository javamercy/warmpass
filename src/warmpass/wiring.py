"""Composition root that wires Warmpass services to platform and agent adapters."""

import os
import sys
from pathlib import Path
from typing import assert_never

from warmpass.handoff.base import (
    ConversationReader,
    SessionStore,
    TargetSessionWriter,
)
from warmpass.handoff.models import HandoffAgent
from warmpass.models import AgentType
from warmpass.paths import get_store_directory
from warmpass.scheduling.base import OSJobScheduler, SchedulingError
from warmpass.scheduling.service import SchedulerService
from warmpass.scheduling.store import WarmupScheduleStore
from warmpass.warmup.base import WarmupAgent
from warmpass.warmup.service import WarmupService


def _create_warmup_agent(agent_type: AgentType) -> WarmupAgent:
    match agent_type:
        case AgentType.CODEX:
            from warmpass.agents.codex.warmup import CodexWarmupAgent

            return CodexWarmupAgent()

        case AgentType.ANTIGRAVITY:
            from warmpass.agents.antigravity.warmup import AntigravityWarmupAgent

            return AntigravityWarmupAgent()

        case AgentType.CLAUDE:
            from warmpass.agents.claude.warmup import ClaudeWarmupAgent

            return ClaudeWarmupAgent()

        case _:
            assert_never(agent_type)


def create_warmup_service(agent_type: AgentType) -> WarmupService:
    """Create a warmup service configured with the adapter for the given agent."""
    warmup_agent = _create_warmup_agent(agent_type)
    return WarmupService(warmup_agent)


def create_os_job_scheduler() -> OSJobScheduler:
    """Create the OS job scheduler for the current platform, or raise SchedulingError if unsupported."""
    match sys.platform:
        case "darwin":
            from warmpass.scheduling.macos.factory import create_macos_warmup_scheduler

            return create_macos_warmup_scheduler()

        case "win32":
            from warmpass.scheduling.windows.factory import (
                create_windows_warmup_scheduler,
            )

            return create_windows_warmup_scheduler()

        case _:
            raise SchedulingError(f"Unsupported platform '{sys.platform}'. ")


def create_scheduler_service() -> SchedulerService:
    """Create a scheduler service backed by the user data store and current OS job scheduler."""
    scheduler = create_os_job_scheduler()
    store = WarmupScheduleStore(directory=get_store_directory())
    return SchedulerService(store=store, scheduler=scheduler)


def create_session_store(agent: HandoffAgent) -> SessionStore:
    """Create the local session store for the given handoff agent."""
    match agent:
        case HandoffAgent.CLAUDE:
            from warmpass.agents.claude.sessions import (
                ClaudeSessionStore,
                claude_config_directory,
            )

            return ClaudeSessionStore(
                claude_config_directory(environ=os.environ, home=Path.home())
            )

        case HandoffAgent.CODEX:
            from warmpass.agents.codex.sessions import (
                CodexSessionStore,
                codex_home_directory,
            )

            return CodexSessionStore(
                codex_home_directory(environ=os.environ, home=Path.home())
            )

        case _:
            assert_never(agent)


def handoff_agent_executable(agent: HandoffAgent) -> str:
    """Return the CLI executable name for the given handoff agent."""
    match agent:
        case HandoffAgent.CLAUDE:
            return "claude"
        case HandoffAgent.CODEX:
            return "codex"
        case _:
            assert_never(agent)


def create_conversation_reader(agent: HandoffAgent) -> ConversationReader:
    """Create the source conversation reader for the given handoff agent."""
    match agent:
        case HandoffAgent.CLAUDE:
            from warmpass.agents.claude.reader import ClaudeConversationReader
            from warmpass.agents.claude.sessions import claude_config_directory

            return ClaudeConversationReader(
                claude_config_directory(environ=os.environ, home=Path.home())
            )

        case HandoffAgent.CODEX:
            from warmpass.agents.codex.reader import CodexConversationReader
            from warmpass.agents.codex.sessions import codex_home_directory

            return CodexConversationReader(
                codex_home_directory(environ=os.environ, home=Path.home())
            )

        case _:
            assert_never(agent)


def create_target_session_writer(agent: HandoffAgent) -> TargetSessionWriter:
    """Create the target session writer for the given handoff agent."""
    match agent:
        case HandoffAgent.CODEX:
            from warmpass.agents.codex.sessions import codex_home_directory
            from warmpass.agents.codex.writer import CodexSessionWriter

            return CodexSessionWriter(
                codex_home_directory(environ=os.environ, home=Path.home())
            )

        case HandoffAgent.CLAUDE:
            from warmpass.agents.claude.sessions import claude_config_directory
            from warmpass.agents.claude.writer import ClaudeSessionWriter

            return ClaudeSessionWriter(
                claude_config_directory(environ=os.environ, home=Path.home())
            )

        case _:
            assert_never(agent)
