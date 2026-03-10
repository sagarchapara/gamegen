"""
Prompt loader — reads prompt templates from the prompts/ directory
and formats them with provided variables.

To edit a prompt, change the corresponding .txt file in prompts/.
"""

from pathlib import Path
from string import Formatter

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


def load(name: str) -> str:
    """
    Load a raw prompt template by filename (without .txt extension).
    Raises FileNotFoundError if the prompt file doesn't exist.
    """
    path = PROMPTS_DIR / f"{name}.txt"
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8")


def render(name: str, **kwargs) -> str:
    """
    Load a prompt template and substitute {variable_name} placeholders.

    Uses plain string replacement (not str.format) so literal { } braces
    in the template — e.g. JSON examples — are left untouched.

    Example:
        text = render("chapter_generation", title="My Video", transcript="...")
    """
    template = load(name)
    for key, value in kwargs.items():
        template = template.replace("{" + key + "}", str(value))
    return template


def list_prompts() -> list[str]:
    """Return names of all available prompt templates."""
    return [p.stem for p in sorted(PROMPTS_DIR.glob("*.txt"))]
