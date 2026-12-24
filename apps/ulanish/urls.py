from django.urls import path

from . import mcp, oauth, views

urlpatterns = [
    path("sozlamalar/claude/", views.status, name="claude-status"),
    path("claude/mcp", mcp.endpoint, name="claude-mcp"),
    path("claude/ruxsat", oauth.authorize, name="claude-authorize"),
    path("claude/token", oauth.token, name="claude-token"),
    path("claude/register", oauth.register, name="claude-register"),
    path(".well-known/oauth-protected-resource", oauth.resource_metadata),
    path(".well-known/oauth-protected-resource/claude/mcp", oauth.resource_metadata, name="claude-resource"),
    path(".well-known/oauth-authorization-server", oauth.server_metadata, name="claude-server"),
]
