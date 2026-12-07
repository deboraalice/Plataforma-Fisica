(() => {
  document.querySelectorAll("select[data-team-picker]").forEach((select) => {
    const field = select.closest(".field");
    const wrap = select.closest(".input-wrap");
    if (!field || !wrap) return;

    const picker = document.createElement("div");
    picker.className = "team-picker";
    picker.innerHTML = `
      <div class="team-picker-entry">
        <div class="team-picker-chips" aria-live="polite"></div>
        <input type="text" class="team-picker-search" autocomplete="off" aria-autocomplete="list" placeholder="Buscar ou selecionar turmas...">
        <button type="button" class="team-picker-toggle" aria-label="Mostrar turmas" aria-expanded="false">⌄</button>
      </div>
      <div class="team-picker-options" role="listbox" aria-multiselectable="true" hidden></div>
      <p class="team-picker-hint">Deixe vazio para compartilhar com todos os alunos.</p>`;
    wrap.replaceWith(picker);
    picker.append(select);
    const search = picker.querySelector(".team-picker-search");
    const chips = picker.querySelector(".team-picker-chips");
    const optionsList = picker.querySelector(".team-picker-options");
    const toggle = picker.querySelector(".team-picker-toggle");
    const options = [...select.options].map((option) => ({
      value: option.value,
      label: option.textContent.trim(),
      selected: option.selected,
    }));

    function close() {
      optionsList.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
    }

    function render() {
      chips.replaceChildren();
      options.filter((item) => item.selected).forEach((item) => {
        const chip = document.createElement("span");
        chip.className = "team-picker-chip";
        const text = document.createElement("span");
        text.textContent = item.label;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.setAttribute("aria-label", `Remover turma ${item.label}`);
        remove.textContent = "×";
        remove.addEventListener("click", () => {
          item.selected = false;
          sync();
          search.focus();
        });
        chip.append(text, remove);
        chips.append(chip);
      });
      const query = search.value.trim().toLocaleLowerCase("pt-BR");
      optionsList.replaceChildren();
      const matches = options.filter((item) => item.label.toLocaleLowerCase("pt-BR").includes(query));
      matches.forEach((item) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `team-picker-option${item.selected ? " is-selected" : ""}`;
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", String(item.selected));
        const mark = document.createElement("span");
        mark.className = "team-picker-check";
        mark.textContent = item.selected ? "✓" : "";
        const label = document.createElement("span");
        label.textContent = item.label;
        button.append(mark, label);
        button.addEventListener("click", () => {
          item.selected = !item.selected;
          sync();
          search.focus();
        });
        optionsList.append(button);
      });
      if (!matches.length) {
        const empty = document.createElement("p");
        empty.className = "team-picker-empty";
        empty.textContent = options.length ? "Nenhuma turma encontrada." : "Você ainda não tem turmas cadastradas.";
        optionsList.append(empty);
      }
    }

    function sync() {
      options.forEach((item) => {
        const option = [...select.options].find((entry) => entry.value === item.value);
        if (option) option.selected = item.selected;
      });
      select.dispatchEvent(new Event("change", { bubbles: true }));
      render();
    }

    search.addEventListener("focus", () => { optionsList.hidden = false; toggle.setAttribute("aria-expanded", "true"); render(); });
    search.addEventListener("input", render);
    search.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
      if (event.key === "ArrowDown" && !optionsList.hidden) {
        event.preventDefault();
        optionsList.querySelector("button")?.focus();
      }
      if (event.key === "Backspace" && !search.value) {
        const selected = options.filter((item) => item.selected).pop();
        if (selected) { selected.selected = false; sync(); }
      }
    });
    optionsList.addEventListener("keydown", (event) => {
      if (event.key === "Escape") { close(); search.focus(); }
    });
    toggle.addEventListener("click", () => {
      if (!optionsList.hidden) { close(); return; }
      search.focus();
    });
    document.addEventListener("click", (event) => { if (!picker.contains(event.target)) close(); });
    render();
  });
})();
