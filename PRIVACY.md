# Privacy Policy for Dify-Structured-File-Query-Plugin

## Data Handling and Privacy

The **Dify-Structured-File-Query-Plugin** enables users to run SQL queries on structured files provided via HTTP/HTTPS URLs and receive results in JSON or Markdown format. This privacy policy explains how user data is handled during the operation of this plugin.

### Data Collection and Storage

1. **Files**: When processing a query:
   - The file is provided via a URL at the time of use
   - The file is downloaded and loaded directly into memory using secure `BytesIO` streams
   - No part of the input file is written to persistent disk storage
   - The original file content is discarded when processing completes (except for the in-memory cache described below)
   - **No user data is logged or persisted to disk** by the plugin

2. **Query Results**: The output (JSON or Markdown):
   - Is generated solely in response to the user’s explicit request
   - Is returned directly through Dify’s message system
   - Is **not retained, recorded, or persisted** by the plugin after delivery
   - Exists only transiently in memory during response construction

### Data Processing

All data processed by this plugin:
- Remains **entirely within the memory space** of the host server where the plugin is deployed
- Is processed locally using `pandas` and `duckdb`—both in-memory libraries
- Is **never transmitted** to external services, cloud APIs, analytics platforms, or third-party servers
- Exists only for the minimal duration required to parse the file, execute the SQL query, and format the result

### Third-Party Access

The plugin does **not**:
- Share, sell, lease, or disclose any downloaded file data or query results to third parties
- Collect usage statistics, telemetry, logs, or analytics
- Use cookies, device identifiers, or tracking mechanisms
- Depend on or communicate with any external online service for core functionality

> **Note**: All processing occurs **locally** using open-source Python libraries (`pandas`, `duckdb`). No data leaves your Dify environment.

## Remote URL Downloads

If you provide a HTTP/HTTPS URL as the file source, the plugin will make an outbound HTTP/HTTPS request to download that file into memory for processing. The plugin does not support authenticated URL downloads (no custom headers/tokens). HTTPS is recommended.

URL access control (e.g., restricting intranet targets) should be enforced by your deployment network policy. This plugin will attempt to download any reachable HTTP/HTTPS URL you provide.

## In-Memory Cache (Per Conversation)

To improve performance for agent workflows (profile → query), the plugin may keep the downloaded file bytes in an in-memory cache for the duration of the plugin process, keyed by conversation/user context and a `file_ref` token returned by the profiling tool. This cache is not persisted to disk and is not shared with external services.

### User Responsibility

Users of this plugin are responsible for:
- Ensuring they have the legal right to access and process the file at the provided URL
- Complying with applicable data protection regulations (e.g., GDPR, CCPA) when handling personal or sensitive information
- Understanding that while **the plugin itself stores no data**, their Dify platform, hosting infrastructure, or upstream applications may have separate data retention or logging policies
- Securing any downloaded or copied query results according to their own organizational or personal security practices

## Security Measures

The plugin implements the following safeguards to protect user data:
- Uses **in-memory-only processing** via `BytesIO`—no temporary files are created on disk
- Leverages DuckDB’s secure, isolated in-memory database engine with no persistence
- Ensures all DataFrame objects and intermediate structures are automatically garbage-collected after use
- Avoids serialization or caching of user data at any layer
- Runs with minimal privileges in the Dify plugin sandbox environment

## Changes to This Privacy Policy

This privacy policy may be updated to reflect changes in the plugin’s architecture, dependencies, or evolving best practices for data privacy. Any significant updates will be:
- Documented in the plugin’s GitHub repository changelog
- Included in release notes for new versions
- Made available at the same location in the source code

## Contact

If you have questions, concerns, or requests regarding this privacy policy or how your data is handled by this plugin, please contact the plugin author through the official GitHub repository:

https://github.com/Alixy-ai/Dify-Structured-File-Query-Plugin
