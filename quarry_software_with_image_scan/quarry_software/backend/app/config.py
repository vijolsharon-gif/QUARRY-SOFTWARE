from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QMS_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/local.db"
    secret_key: str = "change-me-in-production"
    access_token_minutes: int = 720
    device_id: str = "LOCAL-WB-01"
    data_dir: str = "./data"
    public_base_url: str = "http://localhost:8000"

    # sync (local -> cloud). Leave cloud_url empty on the cloud server itself.
    cloud_url: str = ""
    cloud_token: str = ""

    # weighbridge indicator
    scale_mode: str = "simulator"      # simulator | serial
    scale_port: str = "COM1"
    scale_baud: int = 9600
    scale_parser: str = "generic"      # generic | essae | toledo
    scale_stable_reads: int = 3
    scale_timeout_s: float = 6.0

    # cameras
    camera_mode: str = "simulator"     # simulator | opencv
    camera_front: str = "0"            # index or rtsp:// url
    camera_rear: str = "1"
    camera_sim_plate: str = ""         # simulator only: draw this plate on frames, e.g. TN72AB1234

    # backups
    backup_keep_days: int = 30
    backup_key: str = ""               # Fernet key; empty = unencrypted

    # excel integration (auto-synced workbook storage + templates/import)
    excel_enabled: bool = True
    excel_dir: str = ""                # empty -> <data_dir>/excel

    # notifications (WhatsApp / SMS)
    notify_provider: str = "simulator"  # simulator | webhook
    notify_webhook_url: str = ""
    notify_api_key: str = ""

    # image analysis (plate / slip / indicator -> auto-fill)
    vision_provider: str = "auto"      # auto | claude | tesseract
    vision_api_key: str = ""           # Anthropic API key; empty = offline Tesseract OCR only
    vision_model: str = "claude-sonnet-5-5"

    # e-invoice / e-way bill hooks
    einvoice_provider: str = "simulator"  # simulator | nic_api


settings = Settings()
