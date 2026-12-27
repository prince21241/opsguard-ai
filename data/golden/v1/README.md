# Synthetic golden dataset v1

All documents, policies, currency, jurisdiction, and Q&A examples are invented for software testing. They are not real lending guidance or compliance advice.

The 30 questions cover six categories equally. Every answer is supported verbatim by its declared evidence, including two questions that require two chunks. Documents are in `data/documents/v1/documents.jsonl`. Treat v1 as immutable: publish changed policies or answers under a new version, with corresponding document and prediction versions. IDs are unique within this dataset; chunk IDs are globally unique within the document corpus.

Healthy predictions contain one paraphrased answer and one irrelevant retrieved ID. Broken predictions simulate an index mapping offset by five questions plus empty retrieval on every third query. They deliberately return answers from the wrong policies. Both fixtures cover exactly the same question IDs; neither calls a model or retrieval service.
