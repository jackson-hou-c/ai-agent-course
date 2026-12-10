from langfuse import get_client

langfuse = get_client()


def flush_langfuse():
    langfuse.flush()