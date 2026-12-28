from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    app_name: str = "Campaign Manager"
    app_env: str = "development"
    app_base_url: str = "http://127.0.0.1:8000"
    session_secret: str = "change-this-development-secret-before-deployment"
    token_encryption_key: str = ""
    database_url: str = "sqlite:///./data/campaign_manager.db"
    app_timezone: str = "Asia/Kolkata"
    # Maximum recipients validated/sent in one operational batch.
    max_campaign_contacts: int = 50
    # Total saved audience per campaign, including existing contacts.
    max_campaign_audience_contacts: int = 50
    engagement_lookback_days: int = 90
    salesforce_client_id: str = ""
    salesforce_client_secret: str = ""
    salesforce_login_url: str = "https://login.salesforce.com"
    salesforce_redirect_uri: str = "http://localhost:8000/auth/salesforce/callback"
    salesforce_api_version: str = "v65.0"
    # Keep OAuth scopes aligned with the original Next.js application's proven request.
    salesforce_scopes: str = "api refresh_token"
    sf_account_industry_field: str = "Industry"
    sf_account_industry_group_field: str = ""
    sf_account_team_field: str = ""
    sf_campaign_team_field: str = ""
    sf_account_campaign_type_field: str = ""
    sf_account_country_field: str = "Country__c"
    sf_account_state_field: str = "State__c"
    sf_account_time_zone_field: str = "Time_zone__c"
    sf_account_hq_region_field: str = "Account_HQ_Region_c__c"
    sf_contact_email_field: str = "Email"
    sf_contact_phone_field: str = "Phone"
    sf_contact_mobile_phone_field: str = "MobilePhone"
    sf_contact_opt_out_field: str = "HasOptedOutOfEmail"
    sf_contact_do_not_call_field: str = "DoNotCall"
    power_automate_flow_url: str = ""
    power_automate_shared_secret: str = ""
    reply_io_api_base_url: str = "https://api.reply.io"
    reply_io_api_key: str = ""
    reply_io_webhook_secret: str = ""
    orum_enabled: bool = False
    orum_webhook_signing_key: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    email_daily_limit: int = 50
    worker_poll_seconds: int = 20
    cadence_lease_seconds: int = 900
    cadence_recovery_seconds: int = 900
    auto_migrate_enabled: bool = True
    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
