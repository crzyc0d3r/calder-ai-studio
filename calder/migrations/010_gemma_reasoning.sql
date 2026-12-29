-- Follow the server default only when the owner opts in for Gemma 4.
ALTER TABLE lmstudio_settings ADD COLUMN gemma_reasoning boolean NOT NULL DEFAULT false;
