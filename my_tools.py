"""Add your own tools here. Any function decorated with @registry.tool becomes
something Jarvis can do. This is how you give it control of your own apps.

Tips for small models:
- One clear sentence per description, saying exactly when to use the tool.
- As few parameters as possible, with plain names.
- Return a short sentence describing what happened (Jarvis reads it back).
- Keep the total tool count around 15 or fewer for a 4B model.
"""
from tools import registry

# Example: connect Jarvis to your own app's local API. Uncomment and adapt.
#
# @registry.tool(
#     "Create a new storyboard in my storyboard app about a topic.",
#     params={"topic": {"type": "string", "description": "What the storyboard is about"}},
#     required=["topic"],
# )
# def create_storyboard(topic: str) -> str:
#     import requests
#     r = requests.post("http://localhost:8000/api/storyboards", json={"topic": topic}, timeout=30)
#     r.raise_for_status()
#     return f"Started a storyboard about {topic}."
#
# For anything that changes or deletes data, add a confirmation:
#     confirm=lambda args: f"Delete {args.get('name')}?"
