"""AI steps around the rule engine. The AI reads and explains; engine.py decides."""
import os

# Tracing would send request text to an outside service and break offline replay.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
