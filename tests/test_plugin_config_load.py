def test_import_main_loads_plugin_configuration():
    # Importing main should load manifest/provider/tool YAML without validation errors.
    import main  # noqa: F401

