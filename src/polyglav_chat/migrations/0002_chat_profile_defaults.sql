UPDATE chat_agent_profiles SET provider = 'openai-compatible' WHERE provider = '';
UPDATE chat_agent_profiles SET temperature = 0.7 WHERE temperature = 0.2;
UPDATE chat_agent_profiles SET max_tokens = 8192 WHERE max_tokens = 2048;
UPDATE chat_agent_profiles SET reasoning = 'auto' WHERE reasoning = 'medium';
