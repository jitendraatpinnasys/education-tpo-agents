"""Settings, read once from the environment (or a .env file)."""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/placement_agent"
    college_name: str = "Your college"
    timezone: str = "Asia/Kolkata"

    # Panel sign-in (HTTP Basic). Both must be set, or the panel refuses everyone.
    panel_user: str = ""
    panel_password: str = ""

    # Model used for reading and writing. LLM_PROVIDER picks one; the settings of the others may stay filled in.
    # Without a working model the agent uses its plain fallbacks and says so in every log line.
    llm_provider: Literal["anthropic", "qwen", "ollama", "openai_compat"] = "anthropic"
    llm_timeout_seconds: int = 60  # a model on a machine without a graphics card may need more

    # anthropic. The older names LLM_API_KEY and LLM_MODEL still work.
    anthropic_api_key: str = ""
    anthropic_model: str = ""
    llm_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"

    # qwen: a self-hosted model behind Open WebUI. ollama: a model on this machine, no key needed.
    open_webui_base_url: str = ""
    open_webui_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    llm_primary_model: str = "qwen-fast"
    llm_fallback_model: str = ""  # tried when the primary model fails
    llm_grading_model: str = ""  # feedback on interview answers; empty = the primary model

    # openai_compat: any other server of this kind, with LLM_API_KEY and LLM_MODEL.
    llm_base_url: str = ""

    # WhatsApp Cloud API. "sandbox" sends nothing and only logs.
    whatsapp_mode: str = "sandbox"  # sandbox | live
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_template: str = "placement_update"  # approved template for outside the 24-hour window
    whatsapp_template_lang: str = "en"

    # Where job descriptions arrive. off: only the panel and API. imap: the placement mailbox (for Gmail,
    # an app password). folder: .eml files in mail_folder, for tests; each file is read once.
    mail_mode: str = "off"  # off | imap | folder
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    mail_folder: str = "var/inbox"

    # Shows "Play next day" on the flow page so a whole drive can be tested in minutes, with sample
    # students replying. Never turn this on with real students.
    demo_mode: bool = False
    # How often the worker runs the routine (inbox, daily checks, staff reminders). Empty: every 15 minutes,
    # or every minute in test mode, so a test mail is read soon after it arrives.
    routine_every_minutes: int | None = None
    # Auto mode: the agent confirms clear jobs and approves clear lists itself, and staff are only told. Off
    # (approval mode) until a college trusts it. Staff switch it on the Agent tab; that choice is kept here.
    auto_mode: bool = False
    mode_file: str = "var/agent_mode.json"

    # Agent rules, kept here so a college can change them without code.
    reminder_max: int = 3  # reminders to a student who has not replied to an invitation
    reminder_every_days: int = 2
    quiet_from_hour: int = 21  # no messages from 21:00 ...
    quiet_until_hour: int = 8  # ... to 08:00
    prep_every_days: int = 2  # a practice set every two days until the drive
    prep_questions: int = 5
    mock_days_before: int = 2  # mock interview question this many days before the drive
    mentor_alert_cooldown_days: int = 14
    send_retries: int = 3

    # Fees, left at 0 until they are agreed with the college; the report uses them.
    fee_per_student: int = 0  # per final-year student per year
    fee_per_placement: int = 0  # per verified offer
    first_season_no_yearly_fee: bool = True

    @property
    def routine_minutes(self) -> int:
        return max(1, self.routine_every_minutes or (1 if self.demo_mode else 15))

    @field_validator("*", mode="before")
    @classmethod
    def _trim(cls, v, info):  # a space left at the end of a .env line is not part of the value
        v = v.strip() if isinstance(v, str) else v
        return None if v == "" and info.field_name == "routine_every_minutes" else v


@lru_cache
def settings() -> Settings:
    return Settings()
