CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    title text NOT NULL CHECK (title <> ''),
    body text NOT NULL,
    embedding vector(256) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX notes_tenant_idx ON notes (tenant_id);

-- for ORDER BY embedding <=> …, and for no other operator
CREATE INDEX notes_embedding_idx ON notes USING hnsw (embedding vector_cosine_ops);
