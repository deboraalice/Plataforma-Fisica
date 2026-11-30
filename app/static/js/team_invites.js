(() => {
  const input = document.getElementById("emails");
  const entry = document.getElementById("email-entry");
  const chipsContainer = document.getElementById("email-chips");
  const hiddenValues = document.getElementById("email-values");
  const list = document.getElementById("email-suggestions");
  const status = document.getElementById("email-suggestion-status");
  const form = input?.closest("form");
  const autocomplete = input?.closest(".team-email-autocomplete");
  if (!input || !entry || !chipsContainer || !hiddenValues || !list || !status || !form || !autocomplete) return;

  const emails = [];
  let requestController = null;
  let debounceTimer = null;

  function closeSuggestions() {
    list.replaceChildren();
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
  }

  function renderChips() {
    chipsContainer.replaceChildren();
    emails.forEach((email, index) => {
      const chip = document.createElement("span");
      chip.className = "team-email-chip";
      const text = document.createElement("span");
      text.textContent = email;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "team-email-chip-remove";
      remove.setAttribute("aria-label", `Remover ${email}`);
      remove.textContent = "×";
      remove.addEventListener("click", () => {
        emails.splice(index, 1);
        renderChips();
        input.focus();
      });
      chip.append(text, remove);
      chipsContainer.append(chip);
    });
    hiddenValues.value = emails.join("\n");
  }

  function addEmail(rawEmail) {
    const email = rawEmail.trim().replace(/[,;]+$/, "").trim();
    if (!email) return false;
    clearTimeout(debounceTimer);
    if (requestController) requestController.abort();
    if (!emails.some((existing) => existing.toLowerCase() === email.toLowerCase())) {
      emails.push(email);
      renderChips();
    }
    input.value = "";
    closeSuggestions();
    status.textContent = "";
    return true;
  }

  function addSuggestion(suggestion) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "team-email-suggestion";
    button.setAttribute("role", "option");
    button.setAttribute("aria-label", `${suggestion.name}, ${suggestion.email}`);
    const initial = document.createElement("span");
    initial.className = "team-email-avatar";
    initial.textContent = (suggestion.name || suggestion.email).trim().charAt(0).toLocaleUpperCase();
    const details = document.createElement("span");
    details.className = "team-email-suggestion-details";
    const name = document.createElement("strong");
    name.textContent = suggestion.name;
    const email = document.createElement("span");
    email.textContent = suggestion.email;
    details.append(name, email);
    button.append(initial, details);
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      addEmail(suggestion.email);
      status.textContent = `${suggestion.name} selecionado.`;
      input.focus();
    });
    list.append(button);
  }

  async function searchSuggestions() {
    const query = input.value.trim().toLowerCase();
    if (query.length < 2) {
      closeSuggestions();
      status.textContent = "";
      return;
    }
    if (requestController) requestController.abort();
    requestController = new AbortController();
    try {
      const url = new URL(autocomplete.dataset.suggestionsUrl, window.location.origin);
      url.searchParams.set("q", query);
      const response = await fetch(url, {
        headers: { Accept: "application/json" },
        signal: requestController.signal,
      });
      if (!response.ok) throw new Error("Não foi possível buscar sugestões.");
      const data = await response.json();
      list.replaceChildren();
      (data.suggestions || []).forEach(addSuggestion);
      list.hidden = !(data.suggestions || []).length;
      input.setAttribute("aria-expanded", String(!list.hidden));
      status.textContent = data.suggestions?.length
        ? "Selecione um estudante cadastrado ou continue digitando um e-mail."
        : "Nenhum estudante encontrado. Ao adicionar esse e-mail, o convite ficará pendente.";
    } catch (error) {
      if (error.name !== "AbortError") {
        closeSuggestions();
        status.textContent = "Não foi possível carregar sugestões. Você ainda pode adicionar o e-mail.";
      }
    }
  }

  input.addEventListener("input", () => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(searchSuggestions, 180);
  });

  input.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === "," || event.key === ";") && input.value.trim()) {
      event.preventDefault();
      addEmail(input.value);
    } else if (event.key === "Backspace" && !input.value && emails.length) {
      emails.pop();
      renderChips();
    } else if (event.key === "Escape") {
      closeSuggestions();
    } else if (event.key === "ArrowDown" && !list.hidden) {
      event.preventDefault();
      list.querySelector("button")?.focus();
    }
  });

  entry.addEventListener("click", (event) => {
    if (event.target === entry || event.target === chipsContainer) input.focus();
  });

  list.addEventListener("keydown", (event) => {
    const options = [...list.querySelectorAll("button")];
    const index = options.indexOf(document.activeElement);
    if (event.key === "ArrowDown") {
      event.preventDefault();
      options[Math.min(index + 1, options.length - 1)]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (index <= 0) input.focus();
      else options[index - 1]?.focus();
    } else if (event.key === "Escape") {
      closeSuggestions();
      input.focus();
    }
  });

  form.addEventListener("submit", (event) => {
    if (input.value.trim()) addEmail(input.value);
    if (!emails.length) {
      event.preventDefault();
      input.focus();
      status.textContent = "Adicione ao menos um e-mail para continuar.";
      return;
    }
    hiddenValues.value = emails.join("\n");
  });
})();
