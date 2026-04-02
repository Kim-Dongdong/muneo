import json
import pathlib
import anthropic
from dotenv import load_dotenv

load_dotenv()

state = json.loads(pathlib.Path("batch_state.json").read_text(encoding="utf-8"))
client = anthropic.Anthropic()
result = client.messages.batches.cancel(state["batch_id"])
print("상태:", result.processing_status)
