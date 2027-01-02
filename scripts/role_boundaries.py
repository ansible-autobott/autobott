#!/usr/bin/env python3
"""Check that every Kubernetes role (roles/k8s/core, foundation, services) reads only what it may: run by `make lint`
(and so by CI). roles/k8s/k3s is a host role and is not checked.

A role may read:
- the names it defines itself: its defaults and vars, the facts it sets, the results it registers, its task vars and
  loop variables;
- the shared settings: the top-level names of vars/k8s.yaml, which the "Kubernetes apps" play of autobott.yaml loads
  with vars_files (k8s_config with its keys
  cnpg, postgres, mariadb_operator, mariadb, sso, tls, ..., the admin login k8s_admin_access, ...);
- when it imports a helper of foundation/_helpers (k8s_namespace, k8s_volumes, k8s_postgres, k8s_mariadb,
  k8s_route, k8s_backup), what that
  helper defines (a helper may import another helper the same way);
- Ansible's and Jinja's own names (item, omit, lookup, ansible_check_mode, the facts, ...).

Anything else is a hidden dependency: another role's settings, or a variable that only the host roles define (e.g.
k3s.https_port). Those make a role impossible to move or run without the other. A value that two roles, or a role and
the helpers, both need is a cluster setting (k8s_config, vars/k8s.yaml): the playbook passes no data between roles. The
few allowed exceptions are listed in EXCEPTIONS below, each with its reason.

Usage: role_boundaries.py roles/k8s. Exits 1 and lists every violation, 0 when there is none.
"""

import sys
from pathlib import Path

import yaml
from jinja2 import Environment, nodes
from jinja2 import meta
from jinja2.exceptions import TemplateSyntaxError

# The files whose top-level names are the shared settings every role may read (the cluster settings and the admin
# login), relative to the roles dir (roles/k8s): the vars_files of the "Kubernetes apps" play
SHARED_FILES = ["../../vars/k8s.yaml"]
# The roles others may import, by their bare name: every helper of HELPERS_DIR (added in main), and any role listed
# here (none today). A role that imports one may read what it defines. The helpers are checked like the other roles.
IMPORTABLE = {}
HELPERS_DIR = "foundation/_helpers"
# Upstream files kept as published (excluded from lint too)
SKIP_DIRS = {"files"}

# Exceptions: role -> (reason, the other roles whose defaults it may read). Keep this list short: every entry is a
# role that can't be moved or run without the others.
EXCEPTIONS = {}

# Ansible's own names (magic variables, connection variables and facts start with ansible_) and Jinja's globals
BUILTINS = {
    "item", "omit", "lookup", "query", "q", "now", "undef", "hostvars", "groups", "group_names", "inventory_hostname",
    "inventory_hostname_short", "inventory_dir", "inventory_file", "playbook_dir", "role_path", "role_name",
    "range", "dict", "namespace", "lipsum", "cycler", "joiner", "True", "False", "None", "true", "false", "none",
}

# Task keys whose value is a bare Jinja expression (no {{ }})
BARE_EXPR_KEYS = {"when", "changed_when", "failed_when", "until", "that"}
SET_FACT = {"set_fact", "ansible.builtin.set_fact"}
IMPORT_ROLE = {"import_role", "include_role", "ansible.builtin.import_role", "ansible.builtin.include_role"}

class _AnyName(dict):
    """Filters and tests: Ansible's are not loaded here, and the check only reads the names a template uses."""

    def __contains__(self, key):
        return True

    def get(self, key, default=None):
        return super().get(key, _any_filter)


def _any_filter(*args, **kwargs):
    return None


JINJA = Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])
JINJA.filters = _AnyName(JINJA.filters)
JINJA.tests = _AnyName(JINJA.tests)


class _Loader(yaml.SafeLoader):
    """SafeLoader that reads Ansible's tags (!unsafe, !vault) as plain values."""


_Loader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_scalar(node)
                              if isinstance(node, yaml.ScalarNode) else None)


def load_yaml(path):
    with path.open() as f:
        return list(yaml.load_all(f, Loader=_Loader))


def names_in(template):
    """The top-level names a Jinja template reads, without those it assigns itself."""
    try:
        ast = JINJA.parse(template)
    except TemplateSyntaxError as err:
        raise ValueError(f"can't parse: {err}") from err
    names = meta.find_undeclared_variables(ast)
    # a {% for x in ... %} or {% set x %} inside a string the template splits across lines can still leave its name;
    # drop the names the template assigns anywhere
    assigned = {n.name for n in ast.find_all(nodes.Name) if n.ctx in ("store", "param")}
    return names - assigned


def walk_strings(value, key=None):
    """Every templated string in a YAML value, as a Jinja template (bare expressions wrapped in {{ }})."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from walk_strings(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from walk_strings(v, key)
    elif isinstance(value, str):
        if key in BARE_EXPR_KEYS and "{{" not in value:
            yield "{{ " + value + " }}"
        elif "{{" in value or "{%" in value:
            yield value
    elif isinstance(value, bool) or value is None:
        return


def defined_in_tasks(tasks, out, imports):
    """Collect the names a task list defines, and the roles it imports."""
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        for key in ("block", "rescue", "always"):
            defined_in_tasks(task.get(key), out, imports)
        if isinstance(task.get("register"), str):
            out.add(task["register"])
        if isinstance(task.get("vars"), dict):
            out.update(task["vars"])
        loop_control = task.get("loop_control") or {}
        for key in ("loop_var", "index_var"):
            if isinstance(loop_control.get(key), str):
                out.add(loop_control[key])
        for module in SET_FACT:
            if isinstance(task.get(module), dict):
                out.update(k for k in task[module] if k != "cacheable")
        for module in IMPORT_ROLE:
            if isinstance(task.get(module), dict) and "name" in task[module]:
                imports.add(task[module]["name"])


def yaml_files(role_dir, sub):
    folder = role_dir / sub
    return sorted(folder.glob("*.yaml")) + sorted(folder.glob("*.yml")) if folder.is_dir() else []


def role_defaults(role_dir):
    names = set()
    for sub in ("defaults", "vars"):
        for path in yaml_files(role_dir, sub):
            for doc in load_yaml(path):
                if isinstance(doc, dict):
                    names.update(doc)
    return names


def scan_role(role_dir):
    """(defined names, imported roles, [(file, template)]) of one role."""
    defined = role_defaults(role_dir)
    imports = set()
    templates = []
    for path in yaml_files(role_dir, "tasks"):
        for doc in load_yaml(path):
            defined_in_tasks(doc, defined, imports)
    for sub in ("defaults", "vars", "tasks", "handlers"):
        for path in yaml_files(role_dir, sub):
            for doc in load_yaml(path):
                templates += [(path, t) for t in walk_strings(doc)]
    for path in sorted(role_dir.rglob("*.j2")):
        if not SKIP_DIRS.intersection(path.relative_to(role_dir).parts):
            templates.append((path, path.read_text()))
    return defined, imports, templates


def main(roles_root):
    roles = {}
    for tasks_dir in sorted(roles_root.glob("*/*/tasks")) + sorted(roles_root.glob(f"{HELPERS_DIR}/*/tasks")):
        role_dir = tasks_dir.parent
        roles[str(role_dir.relative_to(roles_root))] = scan_role(role_dir)

    shared = set()
    for shared_file in SHARED_FILES:
        for doc in load_yaml(roles_root / shared_file):
            if isinstance(doc, dict):
                shared.update(doc)
    importable_paths = dict(IMPORTABLE)
    importable_paths.update({path.split("/")[-1]: path for path in roles if path.startswith(HELPERS_DIR + "/")})
    importable = {short: roles[path][0] for short, path in importable_paths.items()}
    all_defaults = {name: role_defaults(roles_root / name) for name in roles}

    problems = []
    for name, (defined, imports, templates) in roles.items():
        allowed = defined | shared | BUILTINS
        for imported in imports:
            if imported in importable:
                allowed |= importable[imported]
            else:
                problems.append(f"{name}: imports the role {imported}; only {', '.join(importable)} may be imported")
        if name in EXCEPTIONS:
            for other, names in all_defaults.items():
                if other != name and other in EXCEPTIONS[name][1]:
                    allowed |= names
        seen = set()
        for path, template in templates:
            try:
                used = names_in(template)
            except ValueError as err:
                problems.append(f"{path.relative_to(roles_root)}: {err}")
                continue
            for var in sorted(used - allowed):
                if var.startswith("ansible_") or (path, var) in seen:
                    continue
                seen.add((path, var))
                owner = next((o for o, data in roles.items() if var in data[0] and o != name), None)
                where = f"a setting of {owner}" if owner else "defined by no k8s role (a host role's?)"
                problems.append(f"{path.relative_to(roles_root)}: reads {var}, {where}")

    if problems:
        print("Role boundaries: a role may read only its own names, the shared settings of "
              f"{' and '.join(SHARED_FILES)} and what the roles it imports define (see scripts/role_boundaries.py).")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"Role boundaries: {len(roles)} roles, no role reads another's settings.")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "roles")))
