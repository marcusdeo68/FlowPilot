"use strict";

function createWorkspaceAccess({ request, expired, lockNavigation, deny, changeName, refreshContext }) {
  const profile = document.querySelector("#access-profile");
  const ownRole = document.querySelector("#access-role");
  const ownId = document.querySelector("#access-user-id");
  const ownNameText = document.querySelector("#access-name");
  const ownAccount = document.querySelector("#access-account");
  const changeNameButton = document.querySelector("#change-name");
  const peoplePanel = document.querySelector("#access-people");
  const people = document.querySelector("#workspace-people");
  const peopleLimit = document.querySelector("#people-limit");
  const admin = document.querySelector("#access-admin");
  const roster = document.querySelector("#workspace-members");
  const history = document.querySelector("#access-history");
  const outgoing = document.querySelector("#outgoing-invitations");
  const offeredLimit = document.querySelector("#offered-limit");
  const memberLimit = document.querySelector("#member-limit");
  const historyLimit = document.querySelector("#history-limit");
  const form = document.querySelector("#grant-access");
  const grantId = document.querySelector("#grant-user-id");
  const grantRole = document.querySelector("#grant-role");
  const refresh = document.querySelector("#refresh-access");
  const feedback = document.querySelector("#access-feedback");
  const status = document.querySelector("#access-status");
  const labels = { owner: "Owner", member: "Member", observer: "Observer" };
  const operationLabels = {
    workspace_created: "Workspace created", member_added: "Access granted",
    membership_changed: "Membership changed",
  };
  let context;
  // User ID to name or null, for the active members only (0140).
  let names = new Map();
  let generation = 0;
  let saving = false;

  function setSaving(value) {
    saving = value;
    admin.inert = value;
    refresh.disabled = value;
    lockNavigation(value);
  }

  function clearLists() {
    names = new Map();
    peoplePanel.hidden = admin.hidden = form.hidden = true;
    people.replaceChildren();
    roster.replaceChildren();
    history.replaceChildren();
    outgoing.replaceChildren();
    form.reset();
  }

  function clearProfile() {
    profile.hidden = refresh.hidden = true;
    ownRole.textContent = ownId.textContent = ownNameText.textContent = ownAccount.textContent = "";
  }

  function clear() {
    generation += 1;
    context = undefined;
    clearProfile();
    status.textContent = feedback.textContent = "";
    clearLists();
    setSaving(false);
  }

  function unavailable() {
    generation += 1;
    context = undefined;
    clearProfile();
    clearLists();
    deny();
    status.textContent = "Access details are unavailable. Refresh workspaces to check your role.";
  }

  function describe(role, active) {
    return labels[role] + " · " + (active ? "Active" : "Inactive");
  }

  // A name is whatever its owner typed. It is plain text in an element of its own, so it can
  // neither reorder nor stand in for the ID, which always follows it.
  function isolate(name) {
    const text = document.createElement("bdi");
    text.textContent = name;
    return text;
  }

  function idCode(id, whole = false) {
    const code = document.createElement("code");
    code.textContent = "ID " + (whole ? id : id.slice(0, 8));
    return code;
  }

  // Someone who left has no entry, so only the ID remains.
  function describePerson(id) {
    return names.get(id) ? [isolate(names.get(id)), " ", idCode(id)] : [idCode(id)];
  }

  // For controls: the ID comes first, because a name could be made to read like another.
  function spoken(id) {
    return "ID " + id + (names.get(id) ? ", " + names.get(id) : "");
  }

  function personRow(id, whole) {
    const row = document.createElement("li");
    row.append(stripHolder("access"));
    if (names.has(id)) {
      const title = document.createElement("strong");
      title.append(names.get(id) ? isolate(names.get(id)) : "No name yet");
      if (id === context.id) title.append(" (you)");
      row.append(title);
    }
    row.append(idCode(id, whole));
    return row;
  }

  function renderMember(member) {
    const row = personRow(member.user_id, true);
    const detail = document.createElement("span");
    const own = member.user_id === context.id;
    detail.className = "person-role";
    detail.textContent = describe(member.role, member.active);
    row.append(detail);
    if (!context.canWrite) return row;
    const actions = document.createElement("div");
    actions.className = "actions";
    if (member.active) {
      const role = document.createElement("select");
      role.setAttribute("aria-label", "Role for " + spoken(member.user_id));
      role.append(...Object.entries(labels).map(([value, label]) => new Option(label, value)));
      role.value = member.role;
      const change = document.createElement("button");
      change.type = "button";
      change.textContent = "Save role";
      change.setAttribute("aria-label", "Save role for " + spoken(member.user_id));
      change.disabled = true;
      role.addEventListener("change", () => { change.disabled = role.value === member.role; });
      change.addEventListener("click", () => updateMember(member, role.value, true));
      actions.append(role, change);
    }
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.textContent = member.active ? "Remove access" : "Reactivate access";
    toggle.setAttribute("aria-label", toggle.textContent + " for " + spoken(member.user_id));
    toggle.className = member.active ? "btn-quiet btn-danger" : "btn-quiet";
    toggle.addEventListener("click", () => {
      if (own && member.active && !window.confirm("Remove your own access to this workspace?")) return;
      updateMember(member, member.role, !member.active);
    });
    actions.append(toggle);
    row.append(actions);
    return row;
  }

  function renderChange(change) {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    const details = document.createElement("span");
    const when = document.createElement("time");
    name.textContent = operationLabels[change.operation];
    details.append(...describePerson(change.target_id),
      ` · ${describe(change.to_role, change.to_active)} · version ${change.membership_version}`);
    if (change.from_role) details.append(` · previously ${describe(change.from_role, change.from_active)}`);
    const actor = document.createElement("span");
    actor.append("Changed by ", ...describePerson(change.actor_id));
    when.dateTime = change.created_at;
    when.textContent = new Date(change.created_at).toLocaleString();
    row.append(name, details, actor, when);
    return row;
  }

  function renderInvitation(invitation) {
    const row = document.createElement("li");
    const detail = document.createElement("span");
    detail.textContent = `${invitation.recipient_id} · ${labels[invitation.role]} · Expires ${new Date(invitation.expires_at).toLocaleString()}`;
    row.append(stripHolder("mail"), detail);
    if (context.canWrite) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Revoke invitation";
      button.className = "btn-quiet btn-danger";
      button.addEventListener("click", () => void write(
        "/invitations/" + encodeURIComponent(invitation.id) + "/revoke", "POST",
        { expected_version: invitation.version }, "Invitation revoked.",
      ));
      row.append(button);
    }
    return row;
  }

  async function load(message = "") {
    if (!context?.role || saving) return;
    const version = ++generation;
    const path = context.path;
    const owner = context.role === "owner";
    clearLists();
    refresh.disabled = true;
    feedback.textContent = message;
    status.textContent = "Loading access details…";
    try {
      const [present, members, changes, invitations] = await Promise.all([
        request(path + "/people?limit=100"),
        ...owner ? [
          request(path + "/members?limit=100"),
          request(path + "/membership-history?limit=20"),
          request(path + "/invitations?limit=20"),
        ] : [],
      ]);
      if (version !== generation) return;
      names = new Map(present.map(person => [person.user_id, person.display_name]));
      status.textContent = "";
      if (!owner) {
        people.replaceChildren(...present.map(person => personRow(person.user_id, false)));
        peopleLimit.hidden = present.length < 100;
        peoplePanel.hidden = false;
        return;
      }
      roster.replaceChildren(...members.map(renderMember));
      history.replaceChildren(...changes.map(renderChange));
      outgoing.replaceChildren(...invitations.map(renderInvitation));
      offeredLimit.hidden = invitations.length < 20;
      memberLimit.hidden = members.length < 100;
      historyLimit.hidden = changes.length < 20;
      form.hidden = !context.canWrite;
      admin.hidden = false;
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      if (failure === 403 || failure === 404) unavailable();
      else status.textContent = "Could not load access details. Try refreshing.";
    } finally {
      if (version === generation) refresh.disabled = false;
    }
  }

  async function write(path, method, command, message, own = false) {
    if (context?.role !== "owner" || !context.canWrite || saving || admin.hidden) return;
    const version = ++generation;
    setSaving(true);
    feedback.textContent = "Saving access change…";
    let detail;
    let member;
    try {
      member = await request(context.path + path, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(command),
      }, value => { detail = value; });
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      setSaving(false);
      if (failure === 403) {
        feedback.textContent = "Access change was denied.";
        unavailable();
        return;
      }
      if (failure === 404 && path === "/invitations") {
        feedback.textContent = "No registered user was found for that ID.";
        return;
      }
      if (failure === 422) {
        feedback.textContent = "Check the registered user ID and role.";
        return;
      }
      const notice = detail === "Workspace must keep at least one active owner"
        ? "Keep at least one active owner. Grant ownership to another member before removing or demoting the last owner."
        : failure === 409 && path.startsWith("/invitations")
          ? "Invitation changed, already exists, or the recipient is already a member. Review the current access details."
        : detail === "This person left the workspace and cannot be reactivated"
          ? "This person left the workspace. People who leave cannot be reactivated."
        : failure === 409 ? "Membership changed or already exists. Review the current access details."
          : "Could not confirm the access change. Review the current access details before trying again.";
      if (own) refreshContext(notice);
      else void load(notice);
      return;
    }
    if (version !== generation) return;
    setSaving(false);
    if (own) refreshContext(message, member);
    else void load(message);
  }

  function updateMember(member, role, active) {
    const message = member.active === active ? "Role changed."
      : active ? "Access reactivated." : "Access removed.";
    void write("/members/" + encodeURIComponent(member.user_id), "PATCH", {
      role, active, expected_version: member.version,
    }, message, member.user_id === context?.id);
  }

  function showName(name) { ownNameText.textContent = name || "Not set"; }

  refresh.addEventListener("click", () => void load());
  changeNameButton.addEventListener("click", changeName);
  form.addEventListener("submit", event => {
    event.preventDefault();
    const id = grantId.value.trim();
    if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) {
      feedback.textContent = "Enter the user ID shared by the registered user.";
      return;
    }
    void write("/invitations", "POST", { user_id: id, role: grantRole.value }, "Invitation sent.");
  });

  return {
    clear,
    show(current) {
      context = current;
      if (!current.id || !current.role) {
        status.textContent = "Refresh workspaces to check your role and user ID.";
        return;
      }
      profile.hidden = false;
      ownRole.textContent = labels[current.role];
      ownId.textContent = current.id;
      ownAccount.textContent = current.account;
      showName(current.name);
      changeNameButton.hidden = !current.canWrite;
      refresh.hidden = false;
      void load();
    },
    showFeedback(message) { feedback.textContent = message; },
    renamed(name) {
      if (profile.hidden) return;
      showName(name);
      void load();
    },
  };
}
