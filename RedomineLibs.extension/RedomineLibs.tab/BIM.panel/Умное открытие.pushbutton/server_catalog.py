# -*- coding: utf-8 -*-
"""Чтение справочника и папок Revit Server."""

import io
import json
import re

from System import Environment, Guid, Uri
from System.IO import StreamReader
from System.Net import WebRequest
from System.Text import Encoding


HOST_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.-]*\Z", re.I)
CODE_PATTERN = re.compile(r"\b[A-Z0-9]+-[A-Z0-9.]+\b", re.I)
INVALID_PART = re.compile(r'[\\|?#:*"<>\x00-\x1f]')
REQUEST_TIMEOUT_MS = 15000
INITIAL_FOLDER_KEYWORDS = (u"ов", u"вк", u"koord", u"coord", u"координация")


def load_catalog(path):
    with io.open(path, encoding="utf-8-sig") as source:
        return [
            (unicode(row["revit_version"]), u"revit-{}".format(row["server_number"]),
             row["project_name"])
            for row in json.load(source)
        ]


def project_names(name):
    names = [name, name.split(u" (", 1)[0]]
    for note in re.findall(r"\(([^()]*)\)", name):
        code = CODE_PATTERN.match(note)
        if code and code.group() == note:
            names.append(note)
    return names


def matches_project(query, name):
    return any(query.lower() == candidate.lower() for candidate in project_names(name))


def parse_path(value):
    parts = value[6:].split(u"/")
    if (value[:6].lower() != u"rsn://" or len(parts) < 2
            or not HOST_PATTERN.match(parts[0])
            or any(part in (u"", u".", u"..") or INVALID_PART.search(part)
                   for part in parts[1:])
            or not parts[-1].lower().endswith(u".rvt")):
        raise ValueError(u"Введите полный путь RSN://сервер/папка/модель.rvt.")
    return parts[0], tuple(parts[1:])


def rsn_path(host, parts):
    return u"RSN://{}/{}".format(host, u"/".join(parts))


def contents(host, version, folders):
    address = u"http://{}/RevitServerAdminRESTService{}/AdminRESTService.svc/{}/contents"
    folder_path = Uri.EscapeDataString(u"|".join(folders) or u"|")
    request = WebRequest.Create(address.format(host, version, folder_path))
    request.Proxy = None
    request.Timeout = REQUEST_TIMEOUT_MS
    request.ReadWriteTimeout = REQUEST_TIMEOUT_MS
    request.AllowAutoRedirect = False
    request.Headers.Add("User-Name", Environment.UserName)
    request.Headers.Add("User-Machine-Name", Environment.MachineName)
    request.Headers.Add("Operation-GUID", Guid.NewGuid().ToString())
    response = request.GetResponse()
    try:
        reader = StreamReader(response.GetResponseStream(), Encoding.UTF8)
        try:
            data = json.loads(reader.ReadToEnd())
        finally:
            reader.Dispose()
    finally:
        response.Dispose()
    if not isinstance(data, dict) or "Models" not in data or "Folders" not in data:
        raise ValueError(u"Revit Server вернул неизвестный формат списка папок.")
    return data


def find_models(host, version, project, query):
    preferred = (project.split(u" (", 1)[0],)
    root_models = set()
    errors = []
    try:
        projects = [(preferred, contents(host, version, preferred))]
    except Exception as folder_error:
        try:
            root = contents(host, version, ())
        except Exception:
            return set(), [u"{}: {}".format(rsn_path(host, preferred), unicode(folder_error))], [], set()
        names = {name.lower() for name in project_names(project)}
        projects = []
        for item in root["Folders"] or []:
            if item["Name"].lower() in names:
                folder = (item["Name"],)
                try:
                    projects.append((folder, contents(host, version, folder)))
                except Exception as error:
                    errors.append(u"{}: {}".format(rsn_path(host, folder), unicode(error)))
        root_models.update(
            rsn_path(host, (item["Name"],)) for item in root["Models"] or []
            if item["Name"].lower() == query.lower() + u".rvt"
        )
        if not projects and not root_models and not errors:
            errors.append(u"{}: папка «{}» не найдена.".format(host, project))

    priority = []
    remaining = []
    for folder, data in projects:
        root_models.update(model_paths(host, folder, data))
        for child in child_folders(folder, data):
            name = child[-1].lower()
            if any(keyword in name for keyword in INITIAL_FOLDER_KEYWORDS):
                priority.append(child)
            else:
                remaining.append(child)
    models, scan_errors, failed = scan_models(host, version, priority)
    return models, errors + scan_errors, remaining + failed, root_models


def model_paths(host, folder, data):
    return {rsn_path(host, folder + (item["Name"],))
            for item in data["Models"] or [] if item["Name"].lower().endswith(u".rvt")}


def child_folders(folder, data):
    return [folder + (item["Name"],) for item in data["Folders"] or []
            if item.get("HasContents", True)]


def scan_models(host, version, roots):
    folders = list(roots)
    models = set()
    errors = []
    failed = []
    while folders:
        folder = folders.pop()
        try:
            data = contents(host, version, folder)
        except Exception as error:
            errors.append(u"{}: {}".format(rsn_path(host, folder), unicode(error)))
            failed.append(folder)
            continue
        models.update(model_paths(host, folder, data))
        folders.extend(child_folders(folder, data))
    return models, errors, failed
