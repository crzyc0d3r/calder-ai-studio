-- Empty means use the sole available chat model, if one exists.
ALTER TABLE lmstudio_settings ADD COLUMN chat_model text NOT NULL DEFAULT '';
