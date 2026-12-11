<script lang="ts">
  import { fuzzyFilter, type FuzzyItemResult } from "../lib/fuzzy";

  interface Props {
    id: string;
    value: string;
    options: string[];
    blockedReasons?: Record<string, string>;
    placeholder?: string;
    disabled?: boolean;
    hasError?: boolean;
    ariaLabel?: string;
    onSelect: (rep: string) => void;
  }

  let {
    id,
    value,
    options,
    blockedReasons = {},
    placeholder = "Select rep...",
    disabled = false,
    hasError = false,
    ariaLabel = "Sales representative",
    onSelect,
  }: Props = $props();

  let containerEl = $state<HTMLDivElement | null>(null);
  let inputEl = $state<HTMLInputElement | null>(null);
  let isOpen = $state(false);
  let inputText = $state("");
  let searchQuery = $state("");
  let activeIndex = $state(-1);

  $effect(() => {
    if (!isOpen) {
      inputText = value;
      searchQuery = "";
    }
  });

  const orderedMatches = $derived.by(() => {
    const filtered = fuzzyFilter(options, searchQuery);
    const available: FuzzyItemResult[] = [];
    const blocked: FuzzyItemResult[] = [];
    for (const entry of filtered) {
      if (blockedReasons[entry.item]) {
        blocked.push(entry);
      } else {
        available.push(entry);
      }
    }
    return [...available, ...blocked];
  });

  const firstAvailableIndex = $derived(
    orderedMatches.findIndex((entry) => !blockedReasons[entry.item])
  );

  function buildSegments(text: string, indices: number[]): Array<{ text: string; matched: boolean }> {
    if (indices.length === 0) {
      return [{ text, matched: false }];
    }
    const indexSet = new Set(indices);
    const segments: Array<{ text: string; matched: boolean }> = [];
    let currentText = "";
    let currentMatched = indexSet.has(0);

    for (let i = 0; i < text.length; i += 1) {
      const matched = indexSet.has(i);
      if (matched === currentMatched) {
        currentText += text[i];
      } else {
        if (currentText) {
          segments.push({ text: currentText, matched: currentMatched });
        }
        currentText = text[i];
        currentMatched = matched;
      }
    }
    if (currentText) {
      segments.push({ text: currentText, matched: currentMatched });
    }
    return segments;
  }

  function openDropdown(clearSearch = false) {
    if (disabled) return;
    isOpen = true;
    searchQuery = clearSearch ? "" : inputText === value ? "" : inputText;
    activeIndex = firstAvailableIndex;
  }

  function closeAndCommit() {
    if (!isOpen) return;
    isOpen = false;
    const trimmed = inputText.trim();
    if (!trimmed) {
      if (value !== "") {
        onSelect("");
      }
      inputText = "";
      searchQuery = "";
      activeIndex = -1;
      return;
    }

    const exact = options.find(
      (opt) => opt.toLowerCase() === trimmed.toLowerCase() && !blockedReasons[opt]
    );
    if (exact) {
      if (exact !== value) {
        onSelect(exact);
      }
      inputText = exact;
    } else {
      inputText = value;
    }
    searchQuery = "";
    activeIndex = -1;
  }

  function selectOption(rep: string) {
    if (blockedReasons[rep]) return;
    isOpen = false;
    inputText = rep;
    searchQuery = "";
    activeIndex = -1;
    onSelect(rep);
  }

  function handleClear(event: MouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (disabled) return;
    inputText = "";
    searchQuery = "";
    onSelect("");
    isOpen = true;
    activeIndex = firstAvailableIndex;
    inputEl?.focus();
  }

  function moveActive(step: 1 | -1) {
    const len = orderedMatches.length;
    if (len === 0) {
      activeIndex = -1;
      return;
    }
    let idx = activeIndex;
    for (let tries = 0; tries < len; tries += 1) {
      idx = idx === -1 ? (step === 1 ? 0 : len - 1) : (idx + step + len) % len;
      if (!blockedReasons[orderedMatches[idx].item]) {
        activeIndex = idx;
        return;
      }
    }
    activeIndex = -1;
  }

  function handleInput(event: Event) {
    const target = event.currentTarget as HTMLInputElement;
    inputText = target.value;
    searchQuery = target.value;
    if (!isOpen) {
      isOpen = true;
    }
    if (!target.value.trim() && value !== "") {
      onSelect("");
    }
    activeIndex = firstAvailableIndex;
  }

  function handleKeydown(event: KeyboardEvent) {
    if (disabled) return;

    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!isOpen) {
        openDropdown(true);
      } else {
        moveActive(1);
      }
      return;
    }

    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!isOpen) {
        openDropdown(true);
      } else {
        moveActive(-1);
      }
      return;
    }

    if (event.key === "Enter") {
      if (isOpen) {
        event.preventDefault();
        if (activeIndex >= 0 && activeIndex < orderedMatches.length) {
          const candidate = orderedMatches[activeIndex];
          if (candidate && !blockedReasons[candidate.item]) {
            selectOption(candidate.item);
            return;
          }
        }
        const firstAvailable = orderedMatches.find((entry) => !blockedReasons[entry.item]);
        if (firstAvailable && searchQuery.trim()) {
          selectOption(firstAvailable.item);
        }
      }
      return;
    }

    if (event.key === "Escape") {
      if (isOpen) {
        event.preventDefault();
        isOpen = false;
        inputText = value;
        searchQuery = "";
        activeIndex = -1;
      }
      return;
    }

    if (event.key === "Tab") {
      closeAndCommit();
    }
  }

  function handleWindowMouseDown(event: MouseEvent) {
    if (isOpen && containerEl && !containerEl.contains(event.target as Node)) {
      closeAndCommit();
    }
  }
</script>

<svelte:window onmousedown={handleWindowMouseDown} />

<div bind:this={containerEl} class="relative w-full">
  <div class="relative flex items-center">
    <input
      bind:this={inputEl}
      {id}
      type="text"
      role="combobox"
      autocomplete="off"
      aria-label={ariaLabel}
      aria-expanded={isOpen}
      aria-controls={`${id}-listbox`}
      aria-autocomplete="list"
      value={inputText}
      {placeholder}
      {disabled}
      onfocus={() => openDropdown(true)}
      oninput={handleInput}
      onkeydown={handleKeydown}
      class={`ink-input font-typewriter w-full py-2 pl-3 text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:cursor-not-allowed disabled:opacity-60 ${
        value && !disabled ? "pr-14" : "pr-8"
      } ${hasError ? "border-[#9E2A1C] bg-[#FDE8E5]" : ""}`}
    />

    {#if value && !disabled}
      <button
        type="button"
        tabindex={-1}
        aria-label="Clear selection"
        onclick={handleClear}
        class="absolute right-7 flex h-full cursor-pointer items-center px-1.5 font-typewriter text-xs font-bold text-[#6E6254] hover:text-[#9E2A1C]"
      >
        ×
      </button>
    {/if}

    <button
      type="button"
      tabindex={-1}
      aria-label="Toggle sales rep list"
      {disabled}
      onclick={() => {
        if (isOpen) {
          closeAndCommit();
        } else {
          openDropdown(true);
          inputEl?.focus();
        }
      }}
      class="absolute right-0 flex h-full cursor-pointer items-center px-2.5 text-[#5C5044] hover:text-[#1F1A17] disabled:cursor-not-allowed disabled:opacity-50"
    >
      <svg
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2.5"
        stroke-linecap="square"
        aria-hidden="true"
        class={isOpen ? "rotate-180 transition-transform" : "transition-transform"}
      >
        <polyline points="6 9 12 15 18 9" />
      </svg>
    </button>
  </div>

  {#if isOpen}
    <ul
      id={`${id}-listbox`}
      role="listbox"
      aria-label={ariaLabel}
      class="absolute z-30 mt-1 max-h-52 w-full overflow-y-auto border-2 border-[#1F1A17] bg-[#FFFDF8] shadow-[4px_4px_0px_#1F1A17]"
    >
      {#if orderedMatches.length === 0}
        <li class="font-typewriter px-3 py-2.5 text-xs text-[#6E6254] italic">
          No matching reps found.
        </li>
      {:else}
        {#each orderedMatches as entry, idx (entry.item)}
          {@const blockedReason = blockedReasons[entry.item]}
          {@const isSelected = value === entry.item}
          {@const isActive = idx === activeIndex}
          {@const segments = buildSegments(entry.item, entry.indices)}
          <li role="option" aria-selected={isSelected} aria-disabled={Boolean(blockedReason)}>
            <button
              type="button"
              disabled={Boolean(blockedReason)}
              onmousedown={(e) => {
                e.preventDefault();
                selectOption(entry.item);
              }}
              onmouseenter={() => {
                if (!blockedReason) activeIndex = idx;
              }}
              class={`font-typewriter flex w-full items-center justify-between gap-2 border-b border-dashed border-[#E6DAC6] px-3 py-2 text-left text-xs last:border-b-0 ${
                blockedReason
                  ? "cursor-not-allowed bg-[#F6EFE2] text-[#9E8F7B]"
                  : isActive
                    ? "cursor-pointer bg-[#FFF3C4] font-bold text-[#1F1A17]"
                    : isSelected
                      ? "cursor-pointer bg-[#FAF4E8] font-bold text-[#1F1A17]"
                      : "cursor-pointer text-[#1F1A17] hover:bg-[#FFF3C4]"
              }`}
            >
              <span class="truncate">
                {#each segments as seg}
                  {#if seg.matched}
                    <mark class="bg-[#F4B942] px-0.5 text-[#1F1A17]">{seg.text}</mark>
                  {:else}
                    {seg.text}
                  {/if}
                {/each}
              </span>

              {#if blockedReason}
                <span class="shrink-0 border border-[#CBBBA0] bg-[#FAF4E8] px-1.5 py-0.5 text-[9px] font-bold tracking-wider text-[#6E6254] uppercase">
                  {blockedReason}
                </span>
              {:else if isSelected}
                <span class="shrink-0 text-[10px] font-bold text-[#2A8C82] uppercase">
                  Active
                </span>
              {/if}
            </button>
          </li>
        {/each}
      {/if}
    </ul>
  {/if}
</div>
