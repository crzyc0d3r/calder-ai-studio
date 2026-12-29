-- The library can hold vectors from more than one model and dimension.
-- StreamingDiskANN requires a physical vector(n) column. Partial indexes
-- omit other dimensions. HNSW can index a cast directly on the source.
SELECT set_config('calder.service', 'yes', true);
ALTER TABLE library_vectors
    ADD COLUMN disk_384 vector(384) GENERATED ALWAYS AS
        (CASE WHEN vector_dims(vector)=384 THEN vector END) STORED,
    ADD COLUMN disk_768 vector(768) GENERATED ALWAYS AS
        (CASE WHEN vector_dims(vector)=768 THEN vector END) STORED;

CREATE INDEX library_hnsw_384 ON library_vectors
    USING hnsw ((vector::vector(384)) vector_ip_ops) WHERE vector_dims(vector)=384;
CREATE INDEX library_hnsw_768 ON library_vectors
    USING hnsw ((vector::vector(768)) vector_ip_ops) WHERE vector_dims(vector)=768;
CREATE INDEX library_diskann_384 ON library_vectors
    USING diskann (disk_384 vector_ip_ops) WHERE vector_dims(vector)=384;
CREATE INDEX library_diskann_768 ON library_vectors
    USING diskann (disk_768 vector_ip_ops) WHERE vector_dims(vector)=768;
