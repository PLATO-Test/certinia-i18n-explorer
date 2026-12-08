---
name: i18n-explore
description: Explore Certinia PSA in Salesforce in English, then in a target language, and report its localization problems in report.md.
argument-hint: <base-url> | --charter ID | --role ROLE [--start PATH] [--lang LANGUAGE:LOCALE] [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer
---
Arguments for start_run: $ARGUMENTS
