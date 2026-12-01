"""The apps Oculiz offers to connect, in display order.

The same set HeyClicky shows (its connectors come from Composio too), plus a
few common extras. Logos ship with the app (frontend/assets/apps/<slug>.svg,
from Composio's public logo CDN) so the screen looks complete offline. Search
in the Connect Apps screen also reaches the rest of Composio's catalogue.
"""

from __future__ import annotations

# (slug, name, category, what Oculiz can do with it)
APPS: list[tuple[str, str, str, str]] = [
    # Google
    ("gmail", "Gmail", "Google", "Read, search, draft and send email"),
    ("googlecalendar", "Google Calendar", "Google", "See your schedule, create and move events"),
    ("googledrive", "Google Drive", "Google", "Find, read and organise files"),
    ("googledocs", "Google Docs", "Google", "Read and write documents"),
    ("googlesheets", "Google Sheets", "Google", "Read and update spreadsheets"),
    ("googleslides", "Google Slides", "Google", "Read and build presentations"),
    ("googlemeet", "Google Meet", "Google", "Create meetings and get links"),
    ("googletasks", "Google Tasks", "Google", "Add and complete tasks"),
    ("googlephotos", "Google Photos", "Google", "Find photos and albums"),
    ("youtube", "YouTube", "Google", "Search videos, manage playlists"),
    # Microsoft
    ("outlook", "Outlook", "Microsoft", "Email and calendar in Outlook"),
    ("microsoft_teams", "Microsoft Teams", "Microsoft", "Read and send Teams messages"),
    ("one_drive", "OneDrive", "Microsoft", "Find and manage your files"),
    ("share_point", "SharePoint", "Microsoft", "Sites, lists and documents"),
    ("excel", "Excel", "Microsoft", "Read and update workbooks"),
    # Messaging
    ("slack", "Slack", "Messaging", "Read channels, send messages"),
    ("discord", "Discord", "Messaging", "Read and post in your servers"),
    ("whatsapp", "WhatsApp", "Messaging", "Send WhatsApp Business messages"),
    ("telegram", "Telegram", "Messaging", "Send messages with your bot"),
    ("zoom", "Zoom", "Messaging", "Create meetings, get recordings"),
    # Notes & projects
    ("notion", "Notion", "Notes & projects", "Search, read and write pages and databases"),
    ("linear", "Linear", "Notes & projects", "Create and update issues"),
    ("jira", "Jira", "Notes & projects", "Create and track issues"),
    ("confluence", "Confluence", "Notes & projects", "Search and edit wiki pages"),
    ("asana", "Asana", "Notes & projects", "Tasks and projects"),
    ("trello", "Trello", "Notes & projects", "Boards, lists and cards"),
    ("clickup", "ClickUp", "Notes & projects", "Tasks, docs and goals"),
    ("monday", "monday.com", "Notes & projects", "Boards and items"),
    ("todoist", "Todoist", "Notes & projects", "Add and finish to-dos"),
    ("wrike", "Wrike", "Notes & projects", "Projects and tasks"),
    ("basecamp", "Basecamp", "Notes & projects", "Projects, to-dos and messages"),
    ("airtable", "Airtable", "Notes & projects", "Read and update bases"),
    ("calendly", "Calendly", "Notes & projects", "See and share your bookings"),
    ("cal", "Cal.com", "Notes & projects", "Bookings and availability"),
    ("miro", "Miro", "Notes & projects", "Boards and sticky notes"),
    # Files & design
    ("dropbox", "Dropbox", "Files & design", "Find and share files"),
    ("box", "Box", "Files & design", "Files and folders"),
    ("figma", "Figma", "Files & design", "Read files, comments and components"),
    ("canva", "Canva", "Files & design", "Find and create designs"),
    ("docusign", "DocuSign", "Files & design", "Send and track agreements"),
    # Sales & support
    ("hubspot", "HubSpot", "Sales & support", "Contacts, deals and notes"),
    ("salesforce", "Salesforce", "Sales & support", "Accounts, leads and opportunities"),
    ("attio", "Attio", "Sales & support", "Records and lists"),
    ("pipedrive", "Pipedrive", "Sales & support", "Deals and contacts"),
    ("close", "Close", "Sales & support", "Leads, calls and email"),
    ("apollo", "Apollo", "Sales & support", "Find people and companies"),
    ("intercom", "Intercom", "Sales & support", "Conversations and contacts"),
    ("zendesk", "Zendesk", "Sales & support", "Tickets and customers"),
    ("gong", "Gong", "Sales & support", "Calls and insights"),
    ("fireflies", "Fireflies", "Sales & support", "Meeting notes and transcripts"),
    # Marketing & social
    ("mailchimp", "Mailchimp", "Marketing & social", "Audiences and campaigns"),
    ("typeform", "Typeform", "Marketing & social", "Forms and responses"),
    ("tally", "Tally", "Marketing & social", "Forms and responses"),
    ("twitter", "X (Twitter)", "Marketing & social", "Post and read your timeline"),
    ("linkedin", "LinkedIn", "Marketing & social", "Share posts"),
    ("instagram", "Instagram", "Marketing & social", "Posts and insights"),
    ("facebook", "Facebook", "Marketing & social", "Pages and posts"),
    ("tiktok", "TikTok", "Marketing & social", "Videos and insights"),
    ("reddit", "Reddit", "Marketing & social", "Search and post"),
    ("threads", "Threads", "Marketing & social", "Post and read threads"),
    ("spotify", "Spotify", "Marketing & social", "Play music, manage playlists"),
    # Money & shopping
    ("stripe", "Stripe", "Money & shopping", "Payments, customers and invoices"),
    ("quickbooks", "QuickBooks", "Money & shopping", "Invoices and accounts"),
    ("xero", "Xero", "Money & shopping", "Invoices and contacts"),
    ("shopify", "Shopify", "Money & shopping", "Orders, products and customers"),
    ("amazon", "Amazon", "Money & shopping", "Orders and products"),
    ("polymarket", "Polymarket", "Money & shopping", "Markets and prices"),
    # Developers
    ("github", "GitHub", "Developers", "Repos, issues and pull requests"),
    ("gitlab", "GitLab", "Developers", "Projects, issues and merge requests"),
    ("bitbucket", "Bitbucket", "Developers", "Repos and pull requests"),
    ("vercel", "Vercel", "Developers", "Projects and deployments"),
    ("supabase", "Supabase", "Developers", "Projects and databases"),
    ("sentry", "Sentry", "Developers", "Issues and errors"),
    ("posthog", "PostHog", "Developers", "Product analytics"),
    ("pagerduty", "PagerDuty", "Developers", "Incidents and on-call"),
    ("snowflake", "Snowflake", "Developers", "Query your data"),
    ("render", "Render", "Developers", "Services and deploys"),
    ("digital_ocean", "DigitalOcean", "Developers", "Droplets and apps"),
    ("neon", "Neon", "Developers", "Postgres projects"),
    ("resend", "Resend", "Developers", "Send email from your domain"),
    # Research
    ("perplexityai", "Perplexity", "Research", "Answers from the web"),
    ("exa", "Exa", "Research", "Web search for AI"),
    ("firecrawl", "Firecrawl", "Research", "Read and crawl websites"),
]

CATEGORIES = ["Google", "Microsoft", "Messaging", "Notes & projects", "Files & design", "Sales & support",
              "Marketing & social", "Money & shopping", "Developers", "Research"]

BY_SLUG = {a[0]: a for a in APPS}


def entries() -> list[dict]:
    return [{"slug": s, "name": n, "category": c, "description": d, "logo": f"assets/apps/{s}.svg"}
            for s, n, c, d in APPS]
