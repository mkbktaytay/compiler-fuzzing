"""Shared source extraction for API-backed methods; not a generator group."""
import re

def extract_c_code(text):
    blocks = re.findall(r'```(?:c|C)?\s*([\s\S]*?)```', text)
    return (blocks[0] if blocks else text).strip() + '\n'

