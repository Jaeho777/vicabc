"use strict";

// Preserve the church draft across the independent owner search GET.
const ownerSearch = document.getElementById("church-owner-search");
const churchRegistration = document.getElementById("church-registration");
if (ownerSearch && churchRegistration) {
    ownerSearch.addEventListener("submit", () => {
        ownerSearch.elements.draft_name.value = churchRegistration.elements.name.value;
        ownerSearch.elements.draft_plan.value = churchRegistration.elements.plan.value;
    });
}

// Roster lookup is a scoped GET form, so it works without JavaScript too.
