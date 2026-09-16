"""Declarative registry of every OAuth-connectable app and identity provider.

Each entry describes a REAL provider's actual OAuth 2.0 endpoints and scopes —
nothing here is mocked. What makes a connection actually work is the user
supplying their own client_id/client_secret for that provider (BYOK, exactly
like the AI provider API keys in config.py), because each of these services
requires a real registered developer app before any token exchange can
succeed. `docs_url` points at where to register one.

Apps with no meaningful web/OAuth API at all (Microsoft Access, Paint — both
purely local desktop applications) are deliberately NOT listed here: there is
no real integration to build for them.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class OAuthProvider:
    id: str
    label: str
    category: str  # productivity | storage | communication | design | identity
    authorize_url: str
    token_url: str
    scopes: list[str] = field(default_factory=list)
    pkce: bool = False
    extra_authorize_params: dict[str, str] = field(default_factory=dict)
    unlocks: str = ""
    docs_url: str = ""
    # Apple's token endpoint needs a signed JWT as the client "secret" rather
    # than a static string — everything else uses a normal static secret.
    client_secret_kind: str = "static"  # "static" | "apple_jwt" | "none"
    # Identity providers only: where to fetch {email, name, picture} using
    # the access token. Apple has no such endpoint — identity comes from
    # verifying the id_token JWT instead (see auth_flow.py).
    userinfo_url: str = ""


# ---------------------------------------------------------------------------
# App connections — what Operon can act on once granted access.
# ---------------------------------------------------------------------------
APP_REGISTRY: dict[str, OAuthProvider] = {
    "google_workspace": OAuthProvider(
        id="google_workspace",
        label="Google Workspace",
        category="productivity",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=[
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/calendar",
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/documents",
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/presentations",
        ],
        pkce=True,
        extra_authorize_params={"access_type": "offline", "prompt": "consent"},
        unlocks="Gmail, Calendar, Drive, Docs, Sheets, Slides",
        docs_url="https://console.cloud.google.com/apis/credentials",
    ),
    "microsoft_365": OAuthProvider(
        id="microsoft_365",
        label="Microsoft 365",
        category="productivity",
        authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        scopes=[
            "offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send",
            "Calendars.ReadWrite", "Files.ReadWrite.All", "Tasks.ReadWrite",
            "Team.ReadBasic.All", "Channel.ReadBasic.All",
        ],
        pkce=True,
        unlocks="Outlook, Excel, Word, PowerPoint, OneDrive, To Do, Teams",
        docs_url="https://portal.azure.com/#blade/Microsoft_AAD_RegisteredApps/CreateApplicationBlade",
    ),
    "power_bi": OAuthProvider(
        id="power_bi",
        label="Power BI",
        category="productivity",
        authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        scopes=[
            "offline_access",
            "https://analysis.windows.net/powerbi/api/Report.ReadWrite.All",
            "https://analysis.windows.net/powerbi/api/Dataset.ReadWrite.All",
        ],
        pkce=True,
        unlocks="Read and refresh Power BI reports and datasets",
        docs_url="https://portal.azure.com/#blade/Microsoft_AAD_RegisteredApps/CreateApplicationBlade",
    ),
    "slack": OAuthProvider(
        id="slack",
        label="Slack",
        category="communication",
        authorize_url="https://slack.com/oauth/v2/authorize",
        token_url="https://slack.com/api/oauth.v2.access",
        scopes=["channels:read", "channels:history", "chat:write", "users:read"],
        unlocks="Read channels, send messages, look up users",
        docs_url="https://api.slack.com/apps",
    ),
    "ms_teams": OAuthProvider(
        id="ms_teams",
        label="Microsoft Teams",
        category="communication",
        authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        scopes=["offline_access", "User.Read", "Team.ReadBasic.All", "Channel.ReadBasic.All", "ChannelMessage.Send"],
        pkce=True,
        unlocks="Read teams/channels, post messages",
        docs_url="https://portal.azure.com/#blade/Microsoft_AAD_RegisteredApps/CreateApplicationBlade",
    ),
    "notion": OAuthProvider(
        id="notion",
        label="Notion",
        category="productivity",
        authorize_url="https://api.notion.com/v1/oauth/authorize",
        token_url="https://api.notion.com/v1/oauth/token",
        extra_authorize_params={"owner": "user"},
        unlocks="Read and write Notion pages and databases",
        docs_url="https://www.notion.so/my-integrations",
    ),
    "dropbox": OAuthProvider(
        id="dropbox",
        label="Dropbox",
        category="storage",
        authorize_url="https://www.dropbox.com/oauth2/authorize",
        token_url="https://api.dropboxapi.com/oauth2/token",
        scopes=["files.content.write", "files.content.read", "files.metadata.read"],
        pkce=True,
        extra_authorize_params={"token_access_type": "offline"},
        unlocks="Read and write files in Dropbox",
        docs_url="https://www.dropbox.com/developers/apps",
    ),
    "box": OAuthProvider(
        id="box",
        label="Box",
        category="storage",
        authorize_url="https://account.box.com/api/oauth2/authorize",
        token_url="https://api.box.com/oauth2/token",
        unlocks="Read and write files in Box",
        docs_url="https://app.box.com/developers/console",
    ),
    "asana": OAuthProvider(
        id="asana",
        label="Asana",
        category="productivity",
        authorize_url="https://app.asana.com/-/oauth_authorize",
        token_url="https://app.asana.com/-/oauth_token",
        scopes=["default"],
        unlocks="Read and write Asana tasks and projects",
        docs_url="https://app.asana.com/0/my-apps",
    ),
    "canva": OAuthProvider(
        id="canva",
        label="Canva",
        category="design",
        authorize_url="https://www.canva.com/api/oauth/authorize",
        token_url="https://api.canva.com/rest/v1/oauth/token",
        scopes=["design:content:read", "design:content:write", "folder:read", "asset:read"],
        pkce=True,
        unlocks="Create, read and edit Canva designs",
        docs_url="https://www.canva.com/developers/apps",
    ),
}


# ---------------------------------------------------------------------------
# "Sign in with ___" identity providers — narrower scope (just who you are),
# separate from the app-data scopes above so signing in never silently
# grants Gmail/Drive/etc access, and vice versa.
# ---------------------------------------------------------------------------
AUTH_PROVIDERS: dict[str, OAuthProvider] = {
    "google": OAuthProvider(
        id="google",
        label="Google",
        category="identity",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=["openid", "email", "profile"],
        pkce=True,
        unlocks="Sign in with your Google account",
        docs_url="https://console.cloud.google.com/apis/credentials",
        userinfo_url="https://www.googleapis.com/oauth2/v3/userinfo",
    ),
    "apple": OAuthProvider(
        id="apple",
        label="Apple",
        category="identity",
        authorize_url="https://appleid.apple.com/auth/authorize",
        token_url="https://appleid.apple.com/auth/token",
        scopes=["name", "email"],
        extra_authorize_params={"response_mode": "form_post"},
        unlocks="Sign in with your Apple ID",
        docs_url="https://developer.apple.com/account/resources/identifiers/list/serviceId",
        client_secret_kind="apple_jwt",
    ),
}
