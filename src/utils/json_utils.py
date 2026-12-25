import re
import json


def clean_json_output(llm_response_str: str) -> str:
    """Strip thinking blocks and markdown code fences from LLM JSON output."""
    # Remove <think>...</think> blocks (Qwen/Llama4 style)
    clean = re.sub(r'<think>.*?</think>', '', llm_response_str, flags=re.DOTALL)
    # Remove markdown code fences
    clean = re.sub(r'```json\s*', '', clean)
    clean = re.sub(r'```\w*\s*', '', clean)
    clean = re.sub(r'```', '', clean)
    return clean.strip()


def extract_json(text: str):
    """
    Extract the first valid JSON array or object from anywhere in the text.
    Handles LLM responses that have prose before/after the JSON.
    """
    # Try direct parse first
    cleaned = clean_json_output(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Find JSON array
    match = re.search(r'\[.*?\]', cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    # Find JSON object
    match = re.search(r'\{.*?\}', cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError("No valid JSON found", text, 0)
