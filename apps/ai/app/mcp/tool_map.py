"""Every MCP tool name and Jira field id the sync depends on (DASH-A15).

The MCP result formats are NOT verified against the live Atlassian and Notion servers (spec section 14); these
defaults are the first guess and the normalisers are built against the recorded shapes in `fakes.py`. A first live
run may need changes in this file only. UNCONFIRMED: every name below.
"""

# Jira (Atlassian remote MCP)
JIRA_PROJECTS_TOOL = "getVisibleJiraProjects"
JIRA_SEARCH_TOOL = "searchJiraIssuesUsingJql"
JIRA_ISSUE_TOOL = "getJiraIssue"
# Notion MCP
NOTION_SEARCH_TOOL = "notion-search"
NOTION_FETCH_TOOL = "notion-fetch"

# The ONLY tools the client may call. Anything else raises McpWriteBlocked, whatever the server lists (LI-4).
READ_TOOLS = frozenset({JIRA_PROJECTS_TOOL, JIRA_SEARCH_TOOL, JIRA_ISSUE_TOOL, NOTION_SEARCH_TOOL, NOTION_FETCH_TOOL})

STORY_POINTS_FIELD = "customfield_10016"
SPRINT_FIELD = "customfield_10020"
FLAGGED_FIELD = "customfield_10021"
BLOCKER_LABELS = frozenset({"blocked", "blocker"})
BLOCKER_PRIORITY = "blocker"
DONE_CATEGORY = "done"

MILESTONE_PROPERTY = "Milestone"
STATUS_PROPERTY = "Status"
NO_STATUS = "No status"
