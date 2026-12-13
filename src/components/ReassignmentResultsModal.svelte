<script lang="ts">
  import type { ApplyReassignmentResponse, ReassignmentPlan } from "../lib/types";

  interface Props {
    plan: ReassignmentPlan;
    isExporting: boolean;
    isApplying: boolean;
    exportMessage: string | null;
    exportError: string | null;
    applySuccess: boolean;
    applyResult: ApplyReassignmentResponse | null;
    applyError: string | null;
    onExportCsv: () => void;
    onApply: () => void;
    onClose: () => void;
    onResetAndClose: () => void;
  }

  let {
    plan,
    isExporting,
    isApplying,
    exportMessage,
    exportError,
    applySuccess,
    applyResult,
    applyError,
    onExportCsv,
    onApply,
    onClose,
    onResetAndClose,
  }: Props = $props();

  function handleWindowKeydown(event: KeyboardEvent) {
    if (event.key === "Escape") {
      onClose();
    }
  }
</script>

<svelte:window onkeydown={handleWindowKeydown} />

<div
  role="dialog"
  aria-modal="true"
  aria-labelledby="results-modal-title"
  class="fixed inset-0 z-50 flex items-center justify-center bg-[#1F1A17]/60 p-4 sm:p-6"
>
  <section class="ink-card max-h-[90vh] w-full max-w-3xl overflow-y-auto p-3">
    <div class="border border-dashed border-[#CBBBA0] p-6">
      <!-- Header -->
      <div class="flex items-start justify-between gap-4 border-b-2 border-[#1F1A17] pb-4">
        <div class="flex items-center gap-3">
          <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <circle cx="16" cy="16" r="13" fill="#F4B942" stroke="#1F1A17" stroke-width="2" />
            <path
              d="M10 11 C15 13, 18 19, 22 21"
              stroke="#FFF3C4"
              stroke-width="2.5"
              stroke-linecap="round"
            />
            <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
          </svg>
          <div>
            <h2
              id="results-modal-title"
              class="font-display text-2xl font-bold tracking-wide text-[#1F1A17]"
            >
              Reassignment Breakdown
            </h2>
            <p class="font-typewriter text-[11px] tracking-wider text-[#6E6254] uppercase">
              Distribution to New Sales Reps
              {plan.use_custom_weights ? "• Custom Ratio Weights" : "• Equal Split"}
            </p>
          </div>
        </div>

        <button
          type="button"
          onclick={onClose}
          aria-label="Close breakdown"
          class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-2.5 py-1 text-xs font-bold text-[#1F1A17] hover:bg-[#FAF4E8]"
        >
          ×
        </button>
      </div>

      <!-- Receiving Reps Distribution -->
      <div class="mt-5">
        <h3 class="font-typewriter text-xs font-bold tracking-wider text-[#1F1A17] uppercase">
          Receiving Sales Reps ({plan.recipients.length})
        </h3>

        <div class="mt-2 overflow-x-auto border-2 border-[#1F1A17] bg-[#FFFDF8]">
          <table class="font-typewriter w-full border-collapse text-left text-xs">
            <thead>
              <tr class="border-b-2 border-[#1F1A17] bg-[#FAF4E8] text-[11px] uppercase">
                <th class="px-3 py-2 font-bold text-[#5C5044]">Rep</th>
                {#if plan.use_custom_weights}
                  <th class="px-3 py-2 text-right font-bold text-[#5C5044]">Weight</th>
                {/if}
                <th class="px-3 py-2 text-right font-bold text-[#5C5044]">Accounts</th>
                <th class="px-3 py-2 text-right font-bold text-[#5C5044]">Contacts</th>
              </tr>
            </thead>
            <tbody>
              {#each plan.recipients as recipient (recipient.rep)}
                <tr class="border-b border-dashed border-[#D8CCB8] last:border-b-0">
                  <td class="px-3 py-2.5 font-bold text-[#1F1A17]">{recipient.rep}</td>
                  {#if plan.use_custom_weights}
                    <td class="px-3 py-2.5 text-right text-[#5C5044]">×{recipient.weight}</td>
                  {/if}
                  <td class="px-3 py-2.5 text-right font-bold text-[#1F1A17]">
                    +{recipient.accounts_assigned.toLocaleString()}
                  </td>
                  <td class="px-3 py-2.5 text-right font-bold text-[#2A8C82]">
                    +{recipient.contacts_assigned.toLocaleString()}
                  </td>
                </tr>
              {/each}
            </tbody>
            <tfoot>
              <tr class="border-t-2 border-[#1F1A17] bg-[#FAF4E8] text-xs font-bold uppercase">
                <td class="px-3 py-2 text-[#5C5044]">Total</td>
                {#if plan.use_custom_weights}
                  <td class="px-3 py-2"></td>
                {/if}
                <td class="px-3 py-2 text-right text-[#1F1A17]">
                  {plan.total_accounts_distributed.toLocaleString()}
                </td>
                <td class="px-3 py-2 text-right text-[#2A8C82]">
                  {plan.total_contacts_distributed.toLocaleString()}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>

        <p class="font-display mt-3 border-2 border-dashed border-[#CBBBA0] bg-[#FAF4E8] px-3.5 py-2.5 text-xs italic text-[#5C5044]">
          Note: Exact counts and distribution may vary slightly from requested targets so that all Contacts under the same Account remain assigned to the same rep.
        </p>
      </div>

      <!-- Export / Apply Feedback Banners -->
      {#if exportMessage}
        <div
          role="status"
          class="font-typewriter mt-4 border-2 border-[#2A8C82] bg-[#E8F6F4] p-3 text-xs text-[#185952]"
        >
          <p class="font-bold uppercase">CSV Exported</p>
          <p class="mt-1 break-all">{exportMessage}</p>
          <p class="font-display mt-2 border-t border-dashed border-[#2A8C82]/40 pt-2 text-xs italic text-[#185952]">
            This CSV can be used to update Account and Contact owners in Salesforce using the Salesforce Data Import Wizard.
          </p>
        </div>
      {/if}

      {#if exportError}
        <div
          role="alert"
          class="font-typewriter mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]"
        >
          <p class="font-bold uppercase">Export Failed</p>
          <p class="mt-1 break-words">{exportError}</p>
        </div>
      {/if}

      {#if applySuccess && applyResult}
        {#if applyResult.total_errors === 0}
          <div
            role="status"
            class="font-typewriter mt-4 border-2 border-[#2A8C82] bg-[#E8F6F4] p-3 text-xs text-[#185952]"
          >
            <p class="font-bold uppercase">Reassignment Applied</p>
            <p class="mt-1">
              Updated {applyResult.accounts_succeeded.toLocaleString()} Accounts and{" "}
              {applyResult.contacts_succeeded.toLocaleString()} Contacts in Salesforce.
            </p>
          </div>
        {:else}
          <div
            role="alert"
            class="font-typewriter mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]"
          >
            <p class="font-bold uppercase">Reassignment Applied with Errors</p>
            <p class="mt-1">
              Accounts: {applyResult.accounts_succeeded.toLocaleString()} succeeded,{" "}
              {applyResult.accounts_failed.toLocaleString()} failed • Contacts:{" "}
              {applyResult.contacts_succeeded.toLocaleString()} succeeded,{" "}
              {applyResult.contacts_failed.toLocaleString()} failed.
            </p>

            {#if applyResult.unique_errors.length > 0}
              <p class="mt-2 font-bold uppercase">Unique Error Types</p>
              <ul class="mt-1 list-disc space-y-0.5 pl-4">
                {#each applyResult.unique_errors as err (err.error_type)}
                  <li>
                    {err.error_type} ({err.count.toLocaleString()})
                  </li>
                {/each}
              </ul>
            {/if}

            {#if applyResult.error_log}
              <p class="mt-2 break-all border-t border-dashed border-[#9E2A1C]/40 pt-2">
                Full error details saved to{" "}
                <span class="font-bold">{applyResult.error_log.filename}</span> at{" "}
                {applyResult.error_log.path}
              </p>
            {:else if applyResult.error_log_error}
              <p class="mt-2 break-words border-t border-dashed border-[#9E2A1C]/40 pt-2">
                {applyResult.error_log_error}
              </p>
            {/if}
          </div>
        {/if}
      {/if}

      {#if applyError}
        <div
          role="alert"
          class="font-typewriter mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]"
        >
          <p class="font-bold uppercase">Apply Failed</p>
          <p class="mt-1 break-words">{applyError}</p>
        </div>
      {/if}

      <!-- Footer Actions -->
      <div class="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-dashed border-[#D8CCB8] pt-5">
        <button
          type="button"
          onclick={applySuccess ? onResetAndClose : onClose}
          class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FAF4E8]"
        >
          {applySuccess ? "Done & Reset Form" : "Edit Entries"}
        </button>

        <div class="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onclick={onExportCsv}
            disabled={isExporting || isApplying}
            class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FAF4E8] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isExporting ? "Exporting..." : "Export as CSV"}
          </button>

          <button
            type="button"
            onclick={onApply}
            disabled={isApplying || isExporting || applySuccess}
            class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-5 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isApplying ? "Applying..." : applySuccess ? "Applied ✓" : "Apply Reassignment"}
          </button>
        </div>
      </div>
    </div>
  </section>
</div>
