"""Stable keys used by profiles, the target picker and session commands."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    service: str
    mode: str
    title: str
    launch: str
    kind: str
    leaf: str


TARGETS = {
    "desktop": Target("Claude", "桌面端", "Claude Desktop", "Claude", "claude", "desktop"),
    "browser": Target("Claude", "网页版 · Edge", "Claude · Edge", "Claude 网页版", "edge", "browser"),
    "chrome": Target("Claude", "网页版 · Chrome", "Claude · Chrome", "Claude 网页版", "chrome", "claude-chrome"),
    "gemini_web": Target("Google", "网页版 · Edge", "Gemini · Edge", "Gemini 网页版", "gemini_web", "gemini-web"),
    "gemini_chrome": Target("Google", "网页版 · Chrome", "Gemini · Chrome", "Gemini 网页版", "gemini_chrome", "gemini-chrome"),
    "antigravity": Target("Google", "反重力桌面端", "Antigravity", "Antigravity", "antigravity", "antigravity"),
    "gpt_web": Target("OpenAI", "网页版 · Edge", "ChatGPT · Edge", "ChatGPT 网页版", "gpt_web", "gpt-edge"),
    "gpt_chrome": Target("OpenAI", "网页版 · Chrome", "ChatGPT · Chrome", "ChatGPT 网页版", "gpt_chrome", "gpt-chrome"),
    "gpt_app": Target("OpenAI", "Edge 应用模式", "ChatGPT · Edge 应用模式", "ChatGPT 独立网页窗口", "gpt_app", "gpt-app"),
}
GEMINI_URL = "https://gemini.google.com/app"
CHATGPT_URL = "https://chatgpt.com/"

# Existing Edge keys and profile paths stay unchanged when upgrading.
WEB_PAIRS = {"browser": "chrome", "gemini_web": "gemini_chrome", "gpt_web": "gpt_chrome"}
WEB_TABS = {key: edge for edge, chrome in WEB_PAIRS.items() for key in (edge, chrome)}
WEB_BROWSERS = {key: "Edge" if key == tab else "Chrome" for key, tab in WEB_TABS.items()}
BROWSER_HOSTS = {**WEB_BROWSERS, "gpt_app": "Edge"}
