from importlib import import_module


def test_ab_expert_package_imports() -> None:
    module = import_module("app.ab_expert")

    assert module is not None


def test_rag_inference_package_imports() -> None:
    module = import_module("app.rag_inference")

    assert module is not None
