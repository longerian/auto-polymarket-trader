
        CREATE TABLE v3_schema_migrations (
          version INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        ;

        CREATE TABLE candidates (
          candidate_id TEXT PRIMARY KEY,
          workflow_id TEXT NOT NULL,
          candidate_key TEXT NOT NULL,
          market_id TEXT NOT NULL,
          event_id TEXT,
          state TEXT NOT NULL CHECK (state IN ('discovered', 't24_research_pending', 't24_research_valid', 't24_finalized', 't2_scheduled', 't2_research_pending', 't2_finalized', 'no_trade', 'trade_eligible', 'execution_pending', 'executed', 'rejected', 'remote_unknown', 'settled', 'reviewed')),
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          version INTEGER NOT NULL CHECK (version >= 0),
          strategy_id TEXT,
          approval_fingerprint TEXT,
          origin_kind TEXT NOT NULL CHECK (
            origin_kind IN ('native', 'legacy_import')
          ),
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE (workflow_id, candidate_key)
        )
        ;
CREATE INDEX idx_candidates_market ON candidates(market_id);

        CREATE TABLE candidate_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id),
          prior_state TEXT NOT NULL CHECK (prior_state IN ('discovered', 't24_research_pending', 't24_research_valid', 't24_finalized', 't2_scheduled', 't2_research_pending', 't2_finalized', 'no_trade', 'trade_eligible', 'execution_pending', 'executed', 'rejected', 'remote_unknown', 'settled', 'reviewed')),
          result_state TEXT NOT NULL CHECK (result_state IN ('discovered', 't24_research_pending', 't24_research_valid', 't24_finalized', 't2_scheduled', 't2_research_pending', 't2_finalized', 'no_trade', 'trade_eligible', 'execution_pending', 'executed', 'rejected', 'remote_unknown', 'settled', 'reviewed')),
          prior_version INTEGER NOT NULL CHECK (prior_version >= 0),
          result_version INTEGER NOT NULL,
          idempotency_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          input_fingerprint TEXT NOT NULL,
          evidence_json TEXT NOT NULL,
          occurred_at TEXT NOT NULL,
          actor TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          originating_job_id TEXT,
          originating_attempt INTEGER,
          occurrence_id TEXT,
          recorded_at TEXT NOT NULL,
          UNIQUE (candidate_id, idempotency_key),
          UNIQUE (candidate_id, result_version),
          CHECK (result_version = prior_version + 1)
        )
        ;

        CREATE INDEX idx_candidate_events_candidate
        ON candidate_events(candidate_id, result_version)
        ;

        CREATE TABLE legacy_imports (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL UNIQUE,
          source_hash TEXT NOT NULL,
          status TEXT NOT NULL CHECK (
            status IN ('linked', 'legacy_unresolved')
          ),
          candidate_id TEXT REFERENCES candidates(candidate_id),
          snapshot_hash TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          reason TEXT,
          imported_at TEXT NOT NULL
        )
        ;

        CREATE INDEX idx_legacy_imports_candidate
        ON legacy_imports(candidate_id)
        ;

        CREATE TABLE legacy_import_quarantine (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL,
          source_hash TEXT NOT NULL,
          reason TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          quarantined_at TEXT NOT NULL
        )
        ;

        CREATE TABLE jobs (
          job_id TEXT PRIMARY KEY,
          job_type TEXT NOT NULL,
          subject_type TEXT NOT NULL CHECK (
            subject_type IN ('candidate', 'occurrence', 'provider', 'system')
          ),
          subject_id TEXT NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL CHECK (status IN ('scheduled', 'claimed', 'running', 'completed', 'failed', 'expired')),
          scheduled_at TEXT NOT NULL,
          deadline_at TEXT NOT NULL,
          attempt_count INTEGER NOT NULL CHECK (
            typeof(attempt_count) = 'integer' AND attempt_count >= 0
          ),
          max_attempts INTEGER NOT NULL CHECK (
            typeof(max_attempts) = 'integer' AND max_attempts >= 1
          ),
          lease_owner TEXT,
          claim_token TEXT,
          lease_until TEXT,
          input_ref TEXT NOT NULL,
          input_hash TEXT NOT NULL,
          output_ref TEXT,
          output_hash TEXT,
          error_class TEXT CHECK (
            error_class IS NULL OR error_class IN ('transient', 'deterministic', 'invalid_output', 'deadline_expired', 'remote_state_unknown', 'auth', 'quota', 'internal_invariant')
          ),
          error_scope TEXT CHECK (
            error_scope IS NULL OR error_scope IN ('task', 'candidate', 'occurrence', 'provider', 'system')
          ),
          runtime_ref TEXT,
          created_at TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          CHECK (attempt_count <= max_attempts),
          CHECK (
            (error_class IS NULL AND error_scope IS NULL)
            OR (error_class IS NOT NULL AND error_scope IS NOT NULL)
          ),
          CHECK (
            (lease_owner IS NULL AND claim_token IS NULL
               AND lease_until IS NULL)
            OR (lease_owner IS NOT NULL AND claim_token IS NOT NULL
               AND lease_until IS NOT NULL)
          ),
          CHECK ((output_ref IS NULL) = (output_hash IS NULL)),
          CHECK (
            (status = 'scheduled'
               AND lease_owner IS NULL AND started_at IS NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'claimed'
               AND lease_owner IS NOT NULL AND started_at IS NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'running'
               AND lease_owner IS NOT NULL AND started_at IS NOT NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'completed'
               AND lease_owner IS NULL AND completed_at IS NOT NULL
               AND output_ref IS NOT NULL AND error_class IS NULL)
            OR (status IN ('failed', 'expired')
               AND lease_owner IS NULL AND completed_at IS NOT NULL
               AND error_class IS NOT NULL)
          )
        )
        ;
CREATE INDEX idx_jobs_subject ON jobs(subject_type, subject_id);
CREATE INDEX idx_jobs_status_deadline ON jobs(status, deadline_at);

        CREATE TABLE job_transition_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (
            typeof(schema_version) = 'integer' AND schema_version > 0
          ),
          job_id TEXT NOT NULL REFERENCES jobs(job_id),
          sequence INTEGER NOT NULL CHECK (
            typeof(sequence) = 'integer' AND sequence >= 1
          ),
          idempotency_key TEXT NOT NULL,
          fingerprint TEXT NOT NULL CHECK (
            length(fingerprint) = 64
            AND fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          prior_job_json TEXT NOT NULL,
          command_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          prior_status TEXT NOT NULL CHECK (
            prior_status IN ('scheduled', 'claimed', 'running', 'completed', 'failed', 'expired')
          ),
          result_status TEXT NOT NULL CHECK (
            result_status IN ('scheduled', 'claimed', 'running', 'completed', 'failed', 'expired')
          ),
          prior_attempt_count INTEGER NOT NULL CHECK (
            typeof(prior_attempt_count) = 'integer'
            AND prior_attempt_count >= 0
          ),
          result_attempt_count INTEGER NOT NULL CHECK (
            typeof(result_attempt_count) = 'integer'
            AND result_attempt_count >= 0
          ),
          recorded_at TEXT NOT NULL,
          UNIQUE (job_id, sequence),
          UNIQUE (job_id, idempotency_key)
        )
        ;

        CREATE TABLE job_due_selections (
          id INTEGER PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          fingerprint TEXT NOT NULL CHECK (
            length(fingerprint) = 64
            AND fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          request_json TEXT NOT NULL,
          outcome TEXT NOT NULL CHECK (
            outcome IN ('none', 'claimed', 'expired')
          ),
          event_id INTEGER UNIQUE REFERENCES job_transition_events(id),
          recorded_at TEXT NOT NULL,
          CHECK (
            (outcome = 'none' AND event_id IS NULL)
            OR (outcome != 'none' AND event_id IS NOT NULL)
          )
        )
        ;

        CREATE TABLE agent_acceptance_receipts (
          receipt_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          task_id TEXT NOT NULL,
          invocation_id TEXT NOT NULL,
          schema_name TEXT NOT NULL,
          schema_version INTEGER NOT NULL CHECK (
            typeof(schema_version) = 'integer' AND schema_version > 0
          ),
          schema_sha256 TEXT NOT NULL CHECK (
            length(schema_sha256) = 64
            AND schema_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          checked_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        ;

        CREATE TABLE agent_publication_intents (
          publication_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          receipt_id TEXT NOT NULL REFERENCES
            agent_acceptance_receipts(receipt_id),
          receipt_fingerprint TEXT NOT NULL CHECK (
            length(receipt_fingerprint) = 64
            AND receipt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_schema_version INTEGER NOT NULL CHECK (
            typeof(intent_schema_version) = 'integer'
            AND intent_schema_version = 1
          ),
          selected_output_ref TEXT NOT NULL CHECK (
            length(selected_output_ref) > 0
            AND length(selected_output_ref) <= 256
          ),
          selected_output_sha256 TEXT NOT NULL CHECK (
            length(selected_output_sha256) = 64
            AND selected_output_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          root_identity TEXT NOT NULL,
          resolved_root TEXT NOT NULL,
          root_device TEXT NOT NULL CHECK (
            length(root_device) BETWEEN 1 AND 16
            AND root_device NOT GLOB '*[^0-9a-f]*'
          ),
          root_inode TEXT NOT NULL CHECK (
            length(root_inode) BETWEEN 1 AND 16
            AND root_inode NOT GLOB '*[^0-9a-f]*'
          ),
          target_identity TEXT NOT NULL UNIQUE,
          nonce TEXT NOT NULL CHECK (
            length(nonce) = 32
            AND nonce NOT GLOB '*[^0-9a-f]*'
          ),
          prepared_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          UNIQUE (receipt_id, selected_output_ref)
        )
        ;

        CREATE TABLE agent_publication_commits (
          publication_id TEXT PRIMARY KEY REFERENCES
            agent_publication_intents(publication_id),
          commit_schema_version INTEGER NOT NULL CHECK (
            typeof(commit_schema_version) = 'integer'
            AND commit_schema_version = 1
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          receipt_id TEXT NOT NULL,
          receipt_fingerprint TEXT NOT NULL CHECK (
            length(receipt_fingerprint) = 64
            AND receipt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          selected_output_ref TEXT NOT NULL CHECK (
            length(selected_output_ref) > 0
            AND length(selected_output_ref) <= 256
          ),
          selected_output_sha256 TEXT NOT NULL CHECK (
            length(selected_output_sha256) = 64
            AND selected_output_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          root_identity TEXT NOT NULL,
          target_identity TEXT NOT NULL,
          target_bytes INTEGER NOT NULL CHECK (
            typeof(target_bytes) = 'integer' AND target_bytes >= 0
          ),
          target_device TEXT NOT NULL CHECK (
            length(target_device) BETWEEN 1 AND 16
            AND target_device NOT GLOB '*[^0-9a-f]*'
          ),
          target_inode TEXT NOT NULL CHECK (
            length(target_inode) BETWEEN 1 AND 16
            AND target_inode NOT GLOB '*[^0-9a-f]*'
          ),
          committed_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        ;

        CREATE TABLE daily_review_sidecar_occurrences (
          occurrence_id TEXT PRIMARY KEY,
          occurrence_schema_version INTEGER NOT NULL CHECK (
            typeof(occurrence_schema_version) = 'integer'
            AND occurrence_schema_version = 1
          ),
          parent_job_id TEXT NOT NULL UNIQUE REFERENCES jobs(job_id),
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          registered_at TEXT NOT NULL
        )
        ;

        CREATE TABLE daily_review_sidecar_checkpoints (
          checkpoint_id TEXT PRIMARY KEY,
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          checkpoint_schema_version INTEGER NOT NULL CHECK (
            typeof(checkpoint_schema_version) = 'integer'
            AND checkpoint_schema_version = 1
          ),
          sequence INTEGER NOT NULL CHECK (
            typeof(sequence) = 'integer'
            AND sequence BETWEEN 1 AND 8
          ),
          phase TEXT NOT NULL CHECK (
            phase IN ('prepare', 'spawn', 'collect', 'finalize')
          ),
          kind TEXT NOT NULL CHECK (kind IN ('intent', 'completed')),
          idempotency_key TEXT NOT NULL,
          operation_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          occurred_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          predecessor_checkpoint_id TEXT,
          predecessor_fingerprint TEXT CHECK (
            predecessor_fingerprint IS NULL
            OR (
              length(predecessor_fingerprint) = 64
              AND predecessor_fingerprint NOT GLOB '*[^0-9a-f]*'
            )
          ),
          evidence_json TEXT NOT NULL,
          CHECK (
            (predecessor_checkpoint_id IS NULL
               AND predecessor_fingerprint IS NULL)
            OR (predecessor_checkpoint_id IS NOT NULL
               AND predecessor_fingerprint IS NOT NULL)
          ),
          CHECK (
            (sequence = 1 AND predecessor_checkpoint_id IS NULL)
            OR (sequence > 1 AND predecessor_checkpoint_id IS NOT NULL)
          ),
          UNIQUE (occurrence_id, sequence),
          UNIQUE (occurrence_id, phase, kind),
          UNIQUE (occurrence_id, idempotency_key)
        )
        ;

        CREATE TABLE daily_review_sidecar_prepare_manifests (
          manifest_id TEXT PRIMARY KEY,
          occurrence_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          manifest_schema_version INTEGER NOT NULL CHECK (
            typeof(manifest_schema_version) = 'integer'
            AND manifest_schema_version = 1
          ),
          producer_contract TEXT NOT NULL CHECK (
            producer_contract = 'daily_review.dual_judge.prepare'
          ),
          producer_contract_version INTEGER NOT NULL CHECK (
            typeof(producer_contract_version) = 'integer'
            AND producer_contract_version = 1
          ),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_checkpoint_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_operation_key TEXT NOT NULL,
          intent_idempotency_key TEXT NOT NULL,
          manifest_fingerprint TEXT NOT NULL CHECK (
            length(manifest_fingerprint) = 64
            AND manifest_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          work_plan_id TEXT NOT NULL,
          work_plan_sha256 TEXT NOT NULL CHECK (
            length(work_plan_sha256) = 64
            AND work_plan_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          input_count INTEGER NOT NULL CHECK (
            typeof(input_count) = 'integer' AND input_count >= 1
          ),
          work_item_count INTEGER NOT NULL CHECK (
            typeof(work_item_count) = 'integer' AND work_item_count >= 0
          ),
          task_count INTEGER NOT NULL CHECK (
            typeof(task_count) = 'integer' AND task_count >= 0
          ),
          output_expectation_count INTEGER NOT NULL CHECK (
            typeof(output_expectation_count) = 'integer'
            AND output_expectation_count >= 0
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          accepted_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        ;

        CREATE INDEX idx_sidecar_prepare_manifests_parent_job
        ON daily_review_sidecar_prepare_manifests(parent_job_id)
        ;

        CREATE TABLE daily_review_sidecar_spawn_attempt_requests (
          attempt_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          receipt_schema_version INTEGER NOT NULL CHECK (
            typeof(receipt_schema_version) = 'integer'
            AND receipt_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (state = 'requested'),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_operation_key TEXT NOT NULL,
          intent_idempotency_key TEXT NOT NULL,
          descriptor_contract_version INTEGER NOT NULL CHECK (
            typeof(descriptor_contract_version) = 'integer'
            AND descriptor_contract_version = 1
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_unit_count INTEGER NOT NULL CHECK (
            typeof(descriptor_unit_count) = 'integer'
            AND descriptor_unit_count >= 0
          ),
          unit_ordinal INTEGER NOT NULL CHECK (
            typeof(unit_ordinal) = 'integer' AND unit_ordinal >= 1
          ),
          work_item_ordinal INTEGER NOT NULL CHECK (
            typeof(work_item_ordinal) = 'integer'
            AND work_item_ordinal >= 1
          ),
          task_ordinal INTEGER NOT NULL CHECK (
            typeof(task_ordinal) = 'integer' AND task_ordinal >= 1
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          work_item_id TEXT NOT NULL,
          work_item_semantic_sha256 TEXT NOT NULL CHECK (
            length(work_item_semantic_sha256) = 64
            AND work_item_semantic_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          task_id TEXT NOT NULL,
          task_spec_sha256 TEXT NOT NULL CHECK (
            length(task_spec_sha256) = 64
            AND task_spec_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          route_id TEXT NOT NULL,
          route_fingerprint TEXT NOT NULL CHECK (
            length(route_fingerprint) = 64
            AND route_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          blind_packet_id TEXT NOT NULL,
          blind_packet_sha256 TEXT NOT NULL CHECK (
            length(blind_packet_sha256) = 64
            AND blind_packet_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          output_count INTEGER NOT NULL CHECK (
            typeof(output_count) = 'integer' AND output_count >= 1
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          attempt_ordinal INTEGER NOT NULL CHECK (
            typeof(attempt_ordinal) = 'integer' AND attempt_ordinal = 1
          ),
          requested_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (unit_ordinal <= descriptor_unit_count),
          UNIQUE (intent_checkpoint_id, unit_id),
          UNIQUE (intent_checkpoint_id, unit_ordinal)
        )
        ;

        CREATE TABLE daily_review_sidecar_spawn_provider_attempts (
          authorization_id TEXT PRIMARY KEY,
          provider_idempotency_key TEXT NOT NULL UNIQUE,
          spawn_attempt_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_spawn_attempt_requests(attempt_id),
          attempt_schema_version INTEGER NOT NULL CHECK (
            typeof(attempt_schema_version) = 'integer'
            AND attempt_schema_version = 1
          ),
          provider_binding_fingerprint TEXT NOT NULL CHECK (
            length(provider_binding_fingerprint) = 64
            AND provider_binding_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_id TEXT NOT NULL CHECK (
            length(provider_id) > 0 AND length(provider_id) <= 256
          ),
          adapter_id TEXT NOT NULL CHECK (
            length(adapter_id) > 0 AND length(adapter_id) <= 256
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_ordinal INTEGER NOT NULL CHECK (
            typeof(unit_ordinal) = 'integer' AND unit_ordinal >= 1
          ),
          work_item_ordinal INTEGER NOT NULL CHECK (
            typeof(work_item_ordinal) = 'integer'
            AND work_item_ordinal >= 1
          ),
          task_ordinal INTEGER NOT NULL CHECK (
            typeof(task_ordinal) = 'integer' AND task_ordinal >= 1
          ),
          work_item_id TEXT NOT NULL,
          task_id TEXT NOT NULL,
          route_id TEXT NOT NULL,
          blind_packet_id TEXT NOT NULL,
          provider_request_id TEXT NOT NULL,
          dispatch_at TEXT NOT NULL,
          requested_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        ;

        CREATE INDEX idx_spawn_provider_attempts_occurrence
        ON daily_review_sidecar_spawn_provider_attempts(occurrence_id)
        ;

        CREATE TABLE daily_review_sidecar_spawn_provider_outcomes (
          outcome_id TEXT PRIMARY KEY,
          authorization_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_spawn_provider_attempts(authorization_id),
          outcome_schema_version INTEGER NOT NULL CHECK (
            typeof(outcome_schema_version) = 'integer'
            AND outcome_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (
            state IN ('accepted', 'rejected', 'unknown')
          ),
          unknown_reason TEXT CHECK (
            unknown_reason IS NULL
            OR unknown_reason IN (
              'provider_unknown', 'provider_exception', 'provider_timeout',
              'provider_cancelled', 'provider_malformed',
              'restart_unresolved'
            )
          ),
          external_handle TEXT CHECK (
            external_handle IS NULL
            OR (
              length(external_handle) > 0
              AND length(external_handle) <= 256
            )
          ),
          spawn_attempt_id TEXT NOT NULL,
          spawn_attempt_fingerprint TEXT NOT NULL CHECK (
            length(spawn_attempt_fingerprint) = 64
            AND spawn_attempt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          spawn_attempt_idempotency_key TEXT NOT NULL,
          provider_idempotency_key TEXT NOT NULL,
          provider_binding_fingerprint TEXT NOT NULL CHECK (
            length(provider_binding_fingerprint) = 64
            AND provider_binding_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_checkpoint_id TEXT NOT NULL,
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_request_id TEXT NOT NULL,
          provider_request_fingerprint TEXT NOT NULL CHECK (
            length(provider_request_fingerprint) = 64
            AND provider_request_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          observed_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (
            (state = 'accepted' AND external_handle IS NOT NULL
               AND unknown_reason IS NULL)
            OR (state = 'rejected' AND external_handle IS NULL
               AND unknown_reason IS NULL)
            OR (state = 'unknown' AND external_handle IS NULL
               AND unknown_reason IS NOT NULL)
          )
        )
        ;

        CREATE UNIQUE INDEX
          idx_spawn_provider_outcomes_external_handle
        ON daily_review_sidecar_spawn_provider_outcomes(external_handle)
        WHERE external_handle IS NOT NULL
        ;

        CREATE INDEX idx_spawn_provider_outcomes_occurrence
        ON daily_review_sidecar_spawn_provider_outcomes(occurrence_id)
        ;

        CREATE TABLE daily_review_sidecar_spawn_provider_reconciliations (
          observation_id TEXT PRIMARY KEY,
          authorization_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_spawn_provider_attempts(authorization_id),
          original_outcome_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_spawn_provider_outcomes(outcome_id),
          observation_schema_version INTEGER NOT NULL CHECK (
            typeof(observation_schema_version) = 'integer'
            AND observation_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (
            state IN ('accepted', 'rejected', 'unknown')
          ),
          unknown_reason TEXT CHECK (
            unknown_reason IS NULL
            OR unknown_reason IN (
              'provider_unknown', 'provider_absent', 'provider_exception',
              'provider_timeout', 'provider_cancelled', 'provider_malformed'
            )
          ),
          external_handle TEXT CHECK (
            external_handle IS NULL
            OR (
              length(external_handle) > 0
              AND length(external_handle) <= 256
            )
          ),
          provider_idempotency_key TEXT NOT NULL,
          spawn_attempt_id TEXT NOT NULL,
          reconciliation_binding_fingerprint TEXT NOT NULL CHECK (
            length(reconciliation_binding_fingerprint) = 64
            AND reconciliation_binding_fingerprint
              NOT GLOB '*[^0-9a-f]*'
          ),
          lookup_contract TEXT NOT NULL CHECK (
            lookup_contract = 'provider_idempotency_key_v1'
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL,
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_request_id TEXT NOT NULL,
          provider_observed_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (
            (state = 'accepted' AND external_handle IS NOT NULL
               AND unknown_reason IS NULL)
            OR (state = 'rejected' AND external_handle IS NULL
               AND unknown_reason IS NULL)
            OR (state = 'unknown' AND external_handle IS NULL
               AND unknown_reason IS NOT NULL)
          )
        )
        ;

        CREATE UNIQUE INDEX
          idx_spawn_provider_reconciliations_external_handle
        ON daily_review_sidecar_spawn_provider_reconciliations(
          external_handle
        )
        WHERE external_handle IS NOT NULL
        ;

        CREATE INDEX idx_spawn_provider_reconciliations_authorization
        ON daily_review_sidecar_spawn_provider_reconciliations(
          authorization_id
        )
        ;

        CREATE INDEX idx_spawn_provider_reconciliations_occurrence
        ON daily_review_sidecar_spawn_provider_reconciliations(
          occurrence_id
        )
        ;
