<script lang="ts">
  import { onDestroy, type Snippet } from "svelte";
  import RepCombobox from "./RepCombobox.svelte";
  import ReassignmentResultsModal from "./ReassignmentResultsModal.svelte";
  import type {
    ApplyReassignmentResponse,
    ExportCsvResponse,
    ReassignmentPlan,
    RecipientRow,
    SourceRow,
    SubmitProgressResponse,
  } from "../lib/types";

  interface Props {
    salesReps: string[];
    getBackendPort: () => Promise<number>;
    parseApiError: (response: Response) => Promise<string>;
    onBack: () => void;
    onBackendError: (message: string | null) => void;
    backendNotice?: Snippet;
  }

  let {
    salesReps,
    getBackendPort,
    parseApiError,
    onBack,
    onBackendError,
    backendNotice,
  }: Props = $props();

  let nextRowId = 3;
  let sourceRows = $state<SourceRow[]>([{ id: 1, numLeads: "", rep: "" }]);
  let recipientRows = $state<RecipientRow[]>([{ id: 2, rep: "", weight: "1" }]);
  let customizeWeights = $state(false);

  let formError = $state<string | null>(null);
  let showFieldErrors = $state(false);
  let isSubmitting = $state(false);
  let submitProgress = $state<SubmitProgressResponse | null>(null);
  let submitElapsedSeconds = $state(0);

  let submitPollIntervalId: number | null = null;
  let submitElapsedIntervalId: number | null = null;

  function clearSubmitTimers() {
    if (submitPollIntervalId !== null) {
      window.clearInterval(submitPollIntervalId);
      submitPollIntervalId = null;
    }
    if (submitElapsedIntervalId !== null) {
      window.clearInterval(submitElapsedIntervalId);
      submitElapsedIntervalId = null;
    }
  }

  onDestroy(() => {
    clearSubmitTimers();
  });

  function formatProgressStage(stage: SubmitProgressResponse["stage"]): string {
    switch (stage) {
      case "querying":
        return "Querying Salesforce";
      case "filtering":
        return "Filtering & Sampling";
      case "distributing":
        return "Balancing Accounts";
      case "complete":
        return "Complete";
      case "error":
        return "Error";
      default:
        return "Preparing";
    }
  }

  let resultPlan = $state<ReassignmentPlan | null>(null);
  let isExporting = $state(false);
  let isApplying = $state(false);
  let exportMessage = $state<string | null>(null);
  let exportError = $state<string | null>(null);
  let applySuccess = $state(false);
  let applyResult = $state<ApplyReassignmentResponse | null>(null);
  let applyError = $state<string | null>(null);

  function formatExportMessage(data: ExportCsvResponse): string {
    return typeof data.rows === "number"
      ? `Saved ${data.filename} (${data.rows.toLocaleString()} contacts) to ${data.path}`
      : `Saved ${data.filename} to ${data.path}`;
  }

  function extractErrorMessage(err: unknown, fallback: string): string {
    if (err instanceof Error) return err.message;
    if (typeof err === "string") return err;
    return fallback;
  }

  function sanitizeNumLeads(raw: string): string {
    const trimmed = raw.trim();
    if (trimmed === "*") {
      return "*";
    }
    if (trimmed.includes("*")) {
      // If '*' was typed alongside digits, keep '*' if it was newly added at the end/start
      return "*";
    }
    const digitsOnly = trimmed.replace(/\D/g, "").replace(/^0+/, "");
    return digitsOnly;
  }

  function sanitizeWeight(raw: string): string {
    return raw.replace(/\D/g, "").replace(/^0+/, "");
  }

  function isValidNumLeads(value: string): boolean {
    if (value === "*") return true;
    return /^[1-9]\d*$/.test(value);
  }

  function isValidWeight(value: string): boolean {
    return /^[1-9]\d*$/.test(value);
  }

  function getBlockedReasonsForSource(rowId: number): Record<string, string> {
    const reasons: Record<string, string> = {};
    for (const row of sourceRows) {
      if (row.id !== rowId && row.rep) {
        reasons[row.rep] = "Selected";
      }
    }
    for (const row of recipientRows) {
      if (row.rep) {
        reasons[row.rep] = "In Receiving";
      }
    }
    return reasons;
  }

  function getBlockedReasonsForRecipient(rowId: number): Record<string, string> {
    const reasons: Record<string, string> = {};
    for (const row of recipientRows) {
      if (row.id !== rowId && row.rep) {
        reasons[row.rep] = "Selected";
      }
    }
    for (const row of sourceRows) {
      if (row.rep) {
        reasons[row.rep] = "In Current";
      }
    }
    return reasons;
  }

  function addSourceRow() {
    sourceRows = [...sourceRows, { id: nextRowId++, numLeads: "", rep: "" }];
    formError = null;
  }

  function removeSourceRow(id: number) {
    if (sourceRows.length <= 1) return;
    sourceRows = sourceRows.filter((row) => row.id !== id);
    formError = null;
  }

  function addRecipientRow() {
    recipientRows = [...recipientRows, { id: nextRowId++, rep: "", weight: "1" }];
    formError = null;
  }

  function removeRecipientRow(id: number) {
    if (recipientRows.length <= 1) return;
    recipientRows = recipientRows.filter((row) => row.id !== id);
    formError = null;
  }

  function resetForm() {
    sourceRows = [{ id: nextRowId++, numLeads: "", rep: "" }];
    recipientRows = [{ id: nextRowId++, rep: "", weight: "1" }];
    customizeWeights = false;
    formError = null;
    showFieldErrors = false;
    closeResultsModal();
  }

  function closeResultsModal() {
    resultPlan = null;
    exportMessage = null;
    exportError = null;
    applySuccess = false;
    applyResult = null;
    applyError = null;
  }

  function validateForm(): string | null {
    const seenCurrent = new Set<string>();
    for (let i = 0; i < sourceRows.length; i += 1) {
      const row = sourceRows[i];
      if (!isValidNumLeads(row.numLeads)) {
        return `Source entry #${i + 1}: enter a positive whole number (> 0) or "*" for all leads.`;
      }
      if (!row.rep) {
        return `Source entry #${i + 1}: select a current sales rep.`;
      }
      if (seenCurrent.has(row.rep)) {
        return `"${row.rep}" is selected more than once in the current reps group.`;
      }
      seenCurrent.add(row.rep);
    }

    const seenNew = new Set<string>();
    for (let i = 0; i < recipientRows.length; i += 1) {
      const row = recipientRows[i];
      if (!row.rep) {
        return `Receiving entry #${i + 1}: select a receiving sales rep.`;
      }
      if (seenCurrent.has(row.rep)) {
        return `"${row.rep}" cannot be in both the current and receiving rep groups.`;
      }
      if (seenNew.has(row.rep)) {
        return `"${row.rep}" is selected more than once in the receiving reps group.`;
      }
      if (customizeWeights && !isValidWeight(row.weight)) {
        return `Receiving entry #${i + 1}: ratio weight must be a whole number greater than 0.`;
      }
      seenNew.add(row.rep);
    }

    return null;
  }

  async function handleSubmit(event: SubmitEvent) {
    event.preventDefault();
    showFieldErrors = true;
    formError = null;

    const validationError = validateForm();
    if (validationError) {
      formError = validationError;
      return;
    }

    isSubmitting = true;
    submitElapsedSeconds = 0;
    submitProgress = {
      active: true,
      stage: "querying",
      percent: 2,
      message: "Connecting to Salesforce...",
      completed_queries: 0,
      total_queries: sourceRows.length * 4,
      contacts_fetched: 0,
      contacts_total: 0,
    };
    clearSubmitTimers();

    try {
      let backendPort: number;
      let response: Response;
      try {
        backendPort = await getBackendPort();

        submitElapsedIntervalId = window.setInterval(() => {
          submitElapsedSeconds += 1;
        }, 1000);

        const pollProgress = async () => {
          try {
            const progResp = await fetch(
              `http://127.0.0.1:${backendPort}/reassignment/submit/progress`
            );
            if (!progResp.ok || !isSubmitting) return;
            const progData = (await progResp.json()) as SubmitProgressResponse;
            if (isSubmitting) {
              submitProgress = progData;
            }
          } catch {
            // Ignore transient polling failures while submit is in flight.
          }
        };

        submitPollIntervalId = window.setInterval(() => {
          void pollProgress();
        }, 300);

        response = await fetch(`http://127.0.0.1:${backendPort}/reassignment/submit`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            current_owners: sourceRows.map((row) => ({
              rep: row.rep,
              num_leads: row.numLeads,
            })),
            new_owners: recipientRows.map((row) => ({
              rep: row.rep,
              weight: customizeWeights ? Number.parseInt(row.weight, 10) : 1,
            })),
            use_custom_weights: customizeWeights,
          }),
        });
      } catch (err) {
        onBackendError(extractErrorMessage(err, "Unable to reach the background engine."));
        return;
      }

      onBackendError(null);
      if (!response.ok) {
        formError = await parseApiError(response);
        return;
      }

      const plan = (await response.json()) as ReassignmentPlan;
      exportMessage = null;
      exportError = null;
      applySuccess = false;
      applyResult = null;
      applyError = null;
      resultPlan = plan;
    } catch (err) {
      formError = extractErrorMessage(err, "Failed to calculate lead reassignment.");
    } finally {
      clearSubmitTimers();
      isSubmitting = false;
      submitProgress = null;
    }
  }

  async function handleExportCsv() {
    isExporting = true;
    exportMessage = null;
    exportError = null;

    try {
      const backendPort = await getBackendPort();
      const response = await fetch(`http://127.0.0.1:${backendPort}/reassignment/export-csv`, {
        method: "POST",
      });
      onBackendError(null);

      if (!response.ok) {
        exportError = await parseApiError(response);
        return;
      }

      const data = (await response.json()) as ExportCsvResponse;
      exportMessage = formatExportMessage(data);
    } catch (err) {
      exportError = extractErrorMessage(err, "Unable to export CSV file.");
    } finally {
      isExporting = false;
    }
  }

  async function handleApplyReassignment() {
    isApplying = true;
    applyError = null;
    applyResult = null;
    exportMessage = null;
    exportError = null;

    try {
      const backendPort = await getBackendPort();
      const response = await fetch(`http://127.0.0.1:${backendPort}/reassignment/apply`, {
        method: "POST",
      });
      onBackendError(null);

      if (!response.ok) {
        applyError = await parseApiError(response);
        return;
      }

      const data = (await response.json()) as ApplyReassignmentResponse;
      if (!data.applied) {
        applyError = "Apply operation returned false.";
        return;
      }
      applyResult = data;
      applySuccess = true;
      if (data.csv_export) {
        exportMessage = formatExportMessage(data.csv_export);
      } else if (data.csv_export_error) {
        exportError = data.csv_export_error;
      }
    } catch (err) {
      applyError = extractErrorMessage(err, "Unable to apply reassignment.");
    } finally {
      isApplying = false;
    }
  }
</script>

<section class="ink-card w-full max-w-5xl p-3">
  <div class="border border-dashed border-[#CBBBA0] p-5 sm:p-6">
    <!-- Top Heading + Customize Weights Toggle -->
    <div class="flex flex-wrap items-center justify-between gap-4 border-b-2 border-[#1F1A17] pb-4">
      <div class="flex items-center gap-3">
        <svg width="30" height="30" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <circle cx="16" cy="16" r="13" fill="#2A8C82" stroke="#1F1A17" stroke-width="2" />
          <path
            d="M10 10 C15 14, 18 19, 22 22"
            stroke="#AEE4DD"
            stroke-width="2.5"
            stroke-linecap="round"
          />
          <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
        </svg>
        <div>
          <p class="font-typewriter text-[10px] font-bold tracking-[0.2em] text-[#6E6254] uppercase">
            MARBLES Workspace • {salesReps.length} Reps Loaded
          </p>
          <h1 class="font-display text-2xl font-bold tracking-wide text-[#1F1A17] sm:text-3xl">
            Lead Reassignment
          </h1>
        </div>
      </div>

      <!-- Customize Weights Switch -->
      <div class="flex items-center gap-3">
        <span
          id="customize-weights-label"
          class="font-typewriter text-xs font-bold tracking-wider text-[#1F1A17] uppercase"
        >
          Customize Weights
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={customizeWeights}
          aria-labelledby="customize-weights-label"
          onclick={() => {
            customizeWeights = !customizeWeights;
            formError = null;
          }}
          class={`relative inline-flex h-7 w-13 shrink-0 cursor-pointer items-center border-2 border-[#1F1A17] transition-colors ${
            customizeWeights ? "bg-[#F4B942]" : "bg-[#FAF4E8]"
          }`}
        >
          <span
            class={`inline-block h-4 w-4 border-2 border-[#1F1A17] bg-[#FFFDF8] transition-transform ${
              customizeWeights ? "translate-x-7" : "translate-x-1"
            }`}
          ></span>
        </button>
      </div>
    </div>

    <!-- Instructions -->
    <div class="mt-4 border border-dashed border-[#CBBBA0] bg-[#FAF4E8] px-4 py-3">
      <p class="font-display text-sm text-[#3F362E]">
        Reassign leads from one or more current reps over to a receiving group of sales reps:
      </p>
      <ol class="font-typewriter mt-2 space-y-1 text-xs text-[#5C5044]">
        <li>1) Select the number of leads from whichever rep to redistribute (or <code class="border border-[#CBBBA0] bg-[#FFFDF8] px-1 font-bold text-[#1F1A17]">*</code> for all leads).</li>
        <li>2) Select which reps will get the distributed leads.</li>
        <li>3) Optionally, enable custom weights on how the leads get distributed to the receiving reps.</li>
      </ol>

      {#if customizeWeights}
        <div class="mt-3 border-t border-dashed border-[#CBBBA0] pt-2.5">
          <p class="font-typewriter text-xs text-[#1F1A17]">
            <span class="bg-[#FFF3C4] px-1.5 py-0.5 font-bold uppercase">Ratio Weights Enabled:</span>
            Every receiving rep defaults to a weight of <strong>1</strong>. Set a higher integer
            ratio (e.g., weight <strong>2</strong> receives twice as many leads as weight <strong>1</strong>).
          </p>
        </div>
      {/if}
    </div>

    <!-- Main Distribution Form -->
    <form onsubmit={handleSubmit} class="mt-5">
      <div class="flex flex-col gap-3 md:flex-row md:items-stretch">
        <!-- Left "Distribute" Anchor -->
        <div class="flex items-center justify-center py-1 md:shrink-0 md:py-0">
          <span class="font-display border-2 border-[#1F1A17] bg-[#FFFDF8] px-3 py-1 text-sm font-bold italic text-[#1F1A17] shadow-[2px_2px_0px_#1F1A17]">
            Distribute
          </span>
        </div>

        <!-- Current Reps (Source Group) -->
        <div class="flex min-w-0 flex-1 flex-col justify-between border-2 border-[#1F1A17] bg-[#FAF4E8] p-3.5 shadow-[4px_4px_0px_#1F1A17]">
          <div>
            <div class="mb-3 flex items-center justify-between border-b border-dashed border-[#CBBBA0] pb-2">
              <span class="font-typewriter text-[11px] font-bold tracking-wider text-[#5C5044] uppercase">
                From Current Reps
              </span>
              <span class="font-typewriter text-[10px] text-[#6E6254]">
                Int &gt; 0 or *
              </span>
            </div>

            <div class="space-y-2.5">
              {#each sourceRows as row, idx (row.id)}
                {@const numInvalid = showFieldErrors && !isValidNumLeads(row.numLeads)}
                {@const repInvalid = showFieldErrors && !row.rep}
                <div class="flex items-center gap-2">
                  <div class="w-24 shrink-0">
                    <label for={`source-leads-${row.id}`} class="sr-only">
                      Number of leads for source row {idx + 1}
                    </label>
                    <input
                      id={`source-leads-${row.id}`}
                      type="text"
                      inputmode="numeric"
                      value={row.numLeads}
                      placeholder="Num / *"
                      disabled={isSubmitting}
                      oninput={(e) => {
                        const target = e.currentTarget as HTMLInputElement;
                        const cleaned = sanitizeNumLeads(target.value);
                        row.numLeads = cleaned;
                        target.value = cleaned;
                        formError = null;
                      }}
                      class={`ink-input font-typewriter w-full px-2.5 py-2 text-center text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:opacity-60 ${
                        numInvalid ? "border-[#9E2A1C] bg-[#FDE8E5]" : ""
                      }`}
                    />
                  </div>

                  <span class="font-display shrink-0 text-sm italic text-[#5C5044]">from</span>

                  <div class="min-w-0 flex-1">
                    <RepCombobox
                      id={`source-rep-${row.id}`}
                      value={row.rep}
                      options={salesReps}
                      blockedReasons={getBlockedReasonsForSource(row.id)}
                      placeholder="Current Rep..."
                      disabled={isSubmitting}
                      hasError={repInvalid}
                      ariaLabel={`Current sales rep ${idx + 1}`}
                      onSelect={(rep) => {
                        row.rep = rep;
                        formError = null;
                      }}
                    />
                  </div>

                  {#if sourceRows.length > 1}
                    <button
                      type="button"
                      onclick={() => removeSourceRow(row.id)}
                      disabled={isSubmitting}
                      aria-label={`Remove source entry ${idx + 1}`}
                      class="ink-btn font-typewriter shrink-0 cursor-pointer bg-[#FFFDF8] px-2.5 py-2 text-xs font-bold text-[#9E2A1C] hover:bg-[#FDE8E5] disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      ×
                    </button>
                  {/if}
                </div>
              {/each}
            </div>
          </div>

          <div class="mt-4 flex justify-center border-t border-dashed border-[#D8CCB8] pt-3">
            <button
              type="button"
              onclick={addSourceRow}
              disabled={isSubmitting}
              class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-1.5 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FFF3C4] disabled:cursor-not-allowed disabled:opacity-50"
            >
              + Add Entry
            </button>
          </div>
        </div>

        <!-- Middle "to" Connector -->
        <div class="flex items-center justify-center py-1 md:shrink-0 md:py-0">
          <span class="font-display border-2 border-[#1F1A17] bg-[#FFFDF8] px-3 py-1 text-sm font-bold italic text-[#1F1A17] shadow-[2px_2px_0px_#1F1A17]">
            to
          </span>
        </div>

        <!-- Receiving Reps (New Group) -->
        <div class="flex min-w-0 flex-1 flex-col justify-between border-2 border-[#1F1A17] bg-[#FAF4E8] p-3.5 shadow-[4px_4px_0px_#1F1A17]">
          <div>
            <div class="mb-3 flex items-center justify-between border-b border-dashed border-[#CBBBA0] pb-2">
              <span class="font-typewriter text-[11px] font-bold tracking-wider text-[#5C5044] uppercase">
                To Receiving Reps
              </span>
              {#if customizeWeights}
                <span class="font-typewriter text-[10px] font-bold tracking-wider text-[#B8760A] uppercase">
                  Ratio Weight
                </span>
              {/if}
            </div>

            <div class="space-y-2.5">
              {#each recipientRows as row, idx (row.id)}
                {@const repInvalid = showFieldErrors && !row.rep}
                {@const weightInvalid =
                  showFieldErrors && customizeWeights && !isValidWeight(row.weight)}
                <div class="flex items-center gap-2">
                  <div class="min-w-0 flex-1">
                    <RepCombobox
                      id={`recipient-rep-${row.id}`}
                      value={row.rep}
                      options={salesReps}
                      blockedReasons={getBlockedReasonsForRecipient(row.id)}
                      placeholder="New Rep..."
                      disabled={isSubmitting}
                      hasError={repInvalid}
                      ariaLabel={`Receiving sales rep ${idx + 1}`}
                      onSelect={(rep) => {
                        row.rep = rep;
                        formError = null;
                      }}
                    />
                  </div>

                  {#if customizeWeights}
                    <div class="w-20 shrink-0">
                      <label for={`recipient-weight-${row.id}`} class="sr-only">
                        Ratio weight for receiving row {idx + 1}
                      </label>
                      <input
                        id={`recipient-weight-${row.id}`}
                        type="text"
                        inputmode="numeric"
                        value={row.weight}
                        placeholder="1"
                        disabled={isSubmitting}
                        oninput={(e) => {
                          const target = e.currentTarget as HTMLInputElement;
                          const cleaned = sanitizeWeight(target.value);
                          row.weight = cleaned;
                          target.value = cleaned;
                          formError = null;
                        }}
                        onblur={() => {
                          if (!row.weight) {
                            row.weight = "1";
                          }
                        }}
                        class={`ink-input font-typewriter w-full px-2 py-2 text-center text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:opacity-60 ${
                          weightInvalid ? "border-[#9E2A1C] bg-[#FDE8E5]" : ""
                        }`}
                      />
                    </div>
                  {/if}

                  {#if recipientRows.length > 1}
                    <button
                      type="button"
                      onclick={() => removeRecipientRow(row.id)}
                      disabled={isSubmitting}
                      aria-label={`Remove receiving entry ${idx + 1}`}
                      class="ink-btn font-typewriter shrink-0 cursor-pointer bg-[#FFFDF8] px-2.5 py-2 text-xs font-bold text-[#9E2A1C] hover:bg-[#FDE8E5] disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      ×
                    </button>
                  {/if}
                </div>
              {/each}
            </div>
          </div>

          <div class="mt-4 flex justify-center border-t border-dashed border-[#D8CCB8] pt-3">
            <button
              type="button"
              onclick={addRecipientRow}
              disabled={isSubmitting}
              class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-1.5 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FFF3C4] disabled:cursor-not-allowed disabled:opacity-50"
            >
              + Add Entry
            </button>
          </div>
        </div>
      </div>

      {#if formError}
        <div
          role="alert"
          class="font-typewriter mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]"
        >
          <p class="font-bold uppercase">Unable to Calculate Distribution</p>
          <p class="mt-1 break-words">{formError}</p>
        </div>
      {/if}

      {#if backendNotice}
        {@render backendNotice()}
      {/if}

      {#if isSubmitting && submitProgress}
        <div
          role="status"
          aria-live="polite"
          class="mt-4 border-2 border-[#1F1A17] bg-[#FAF4E8] p-3.5 shadow-[4px_4px_0px_#1F1A17]"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <div class="flex items-center gap-1" aria-hidden="true">
                <svg width="14" height="14" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-1">
                  <circle cx="16" cy="16" r="13" fill="#2A8C82" stroke="#1F1A17" stroke-width="2.5" />
                  <circle cx="11" cy="10" r="2.5" fill="#FFFDF8" />
                </svg>
                <svg width="14" height="14" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-2">
                  <circle cx="16" cy="16" r="13" fill="#F4B942" stroke="#1F1A17" stroke-width="2.5" />
                  <circle cx="11" cy="10" r="2.5" fill="#FFFDF8" />
                </svg>
                <svg width="14" height="14" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-3">
                  <circle cx="16" cy="16" r="13" fill="#E05A47" stroke="#1F1A17" stroke-width="2.5" />
                  <circle cx="11" cy="10" r="2.5" fill="#FFFDF8" />
                </svg>
              </div>
              <span class="font-typewriter text-xs font-bold tracking-wider text-[#1F1A17] uppercase">
                {formatProgressStage(submitProgress.stage)}
              </span>
            </div>

            <div class="font-typewriter flex items-center gap-3 text-xs">
              <span class="text-[#6E6254]">{submitElapsedSeconds}s</span>
              <span class="font-bold text-[#1F1A17]">{submitProgress.percent}%</span>
            </div>
          </div>

          <div
            role="progressbar"
            aria-label="Salesforce reassignment calculation progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={submitProgress.percent}
            class="mt-2.5 h-4 w-full overflow-hidden border-2 border-[#1F1A17] bg-[#FFFDF8] shadow-[3px_3px_0px_#1F1A17]"
          >
            <div
              class="progress-shimmer h-full bg-[#2A8C82] transition-[width] duration-300 ease-out"
              style={`width: ${submitProgress.percent}%`}
            ></div>
          </div>

          <p class="font-typewriter mt-2.5 text-[11px] text-[#5C5044]">
            {submitProgress.message || "Querying eligible Salesforce accounts and contacts..."}
          </p>
        </div>
      {/if}

      <!-- Bottom Submit & Navigation Row -->
      <div class="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-dashed border-[#D8CCB8] pt-5">
        <button
          type="button"
          onclick={onBack}
          disabled={isSubmitting}
          class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FAF4E8] disabled:cursor-not-allowed disabled:opacity-50"
        >
          ← Back
        </button>

        <button
          type="submit"
          disabled={isSubmitting}
          class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-8 py-2.5 text-sm font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isSubmitting ? "Querying Salesforce..." : "Submit"}
        </button>

        <button
          type="button"
          onclick={resetForm}
          disabled={isSubmitting}
          class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#6E6254] uppercase hover:bg-[#FAF4E8] hover:text-[#1F1A17] disabled:cursor-not-allowed disabled:opacity-50"
        >
          Reset
        </button>
      </div>
    </form>
  </div>
</section>

{#if resultPlan}
  <ReassignmentResultsModal
    plan={resultPlan}
    {isExporting}
    {isApplying}
    {exportMessage}
    {exportError}
    {applySuccess}
    {applyResult}
    {applyError}
    onExportCsv={handleExportCsv}
    onApply={handleApplyReassignment}
    onClose={closeResultsModal}
    onResetAndClose={resetForm}
  />
{/if}
