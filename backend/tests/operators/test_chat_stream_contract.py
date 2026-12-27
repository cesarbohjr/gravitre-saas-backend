"""The browser's Chat client (AI SDK 6, ``uiMessageChunkSchema``) refuses a chunk with an unknown field and drops the reply."""
from app.operators.assistant_sse import sse_knowledge_base_tool, sse_react_tool_complete, sse_react_tool_start

OPTIONAL = {"providerExecuted", "providerMetadata", "dynamic"}
ALLOWED = {
    "tool-input-available": {"type", "toolCallId", "toolName", "input", "title"} | OPTIONAL,
    "tool-output-available": {"type", "toolCallId", "output", "preliminary"} | OPTIONAL,
}


def test_tool_chunks_carry_only_the_fields_the_browser_accepts():
    events = [
        *sse_knowledge_base_tool(call_id="c", query="q", output={"results": []}),
        sse_react_tool_start(call_id="c", registry_tool_name="assistant_objective_progress", tool_args={}),
        sse_react_tool_complete(call_id="c", registry_tool_name="assistant_objective_progress", observation={"success": True}),
    ]
    assert {e.sse_type for e in events} == set(ALLOWED)
    for event in events:
        assert set(event.payload) <= ALLOWED[event.sse_type], event.payload
