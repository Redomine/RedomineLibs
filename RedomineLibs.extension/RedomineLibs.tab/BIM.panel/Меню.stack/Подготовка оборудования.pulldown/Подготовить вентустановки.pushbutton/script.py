#! /usr/bin/env python
# -*- coding: utf-8 -*-

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")

clr.AddReference("dosymep.Revit.dll")
clr.AddReference("dosymep.Bim4Everyone.dll")

import dosymep
clr.ImportExtensions(dosymep.Revit)
clr.ImportExtensions(dosymep.Bim4Everyone)

from dosymep_libs.bim4everyone import *
from dosymep.Bim4Everyone.SharedParams import SharedParamsConfig
from dosymep.Bim4Everyone import *

import sys
import System
from Autodesk.Revit.DB import *
from pyrevit import revit, forms, script
from Autodesk.Revit.DB.Mechanical import DuctSystemType
from Autodesk.Revit.DB import ConnectorElement, MEPSystemClassification
import os
from pyrevit import revit, forms
from System import Guid
import shutil
import codecs
import datetime
import re
import traceback
from stage_timing import configure_timing, timed_call


uiapp = __revit__  # UIApplication
app = uiapp.Application  # Application

FOLDER_DONE = u"Готово"
FOLDER_ARCHIVE = u"Архив"
LOG_FILE_NAME = u"Подготовить_вентустановки.txt"
LOG_PATH = None
REVIT_BACKUP_RE = re.compile(r"\.\d{4}\.rfa$", re.IGNORECASE)

NAME_KEYS = u"-p = Приточная установка\n-v = Вытяжная установка\n-mo = Вытяжная установка\nВытяжная = Вытяжная установка"
CUSTOM_FORMULAS = u"ADSK_Марка = ADSK_Наименование краткое"
SETTINGS_SECTION = "Redomine_PrepareVentUnits"
XAML_FILE = os.path.join(os.path.dirname(__file__), "SettingsWindow.xaml")


def parse_rules(value, title):
    rules = []
    seen = set()
    for line_number, line in enumerate(value.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if u"=" not in line:
            raise ValueError(u"{}: строка {} должна содержать знак =".format(title, line_number))
        key, result = (part.strip() for part in line.split(u"=", 1))
        if not key or not result:
            raise ValueError(u"{}: в строке {} заполните обе части".format(title, line_number))
        if key in seen:
            raise ValueError(u"{}: ключ «{}» указан дважды".format(title, key))
        seen.add(key)
        rules.append((key, result))
    return rules


class SettingsWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, XAML_FILE)
        self.result = None
        self.config = script.get_config(SETTINGS_SECTION)
        self.child_names_check.IsChecked = getattr(self.config, "child_names", False)
        self.unshare_check.IsChecked = getattr(self.config, "unshare_nested", False)
        self.shared_types_check.IsChecked = getattr(self.config, "shared_parameters_as_type", False)
        self.names_check.IsChecked = getattr(self.config, "names", False)
        self.case_sensitive_check.IsChecked = getattr(self.config, "name_case_sensitive", True)
        self.codes_check.IsChecked = getattr(self.config, "codes", False)
        self.formulas_check.IsChecked = getattr(self.config, "formulas", False)
        self.name_rules_text.Text = getattr(self.config, "name_rules", NAME_KEYS)
        self.formula_rules_text.Text = getattr(self.config, "formula_rules", CUSTOM_FORMULAS)

    def run_click(self, sender, args):
        settings = {
            "child_names": bool(self.child_names_check.IsChecked),
            "unshare_nested": bool(self.unshare_check.IsChecked),
            "shared_parameters_as_type": bool(self.shared_types_check.IsChecked),
            "names": bool(self.names_check.IsChecked),
            "name_case_sensitive": bool(self.case_sensitive_check.IsChecked),
            "codes": bool(self.codes_check.IsChecked),
            "formulas": bool(self.formulas_check.IsChecked),
        }
        try:
            settings["name_rules"] = parse_rules(self.name_rules_text.Text, u"Наименования")
            settings["formula_rules"] = parse_rules(self.formula_rules_text.Text, u"Формулы")
            if settings["names"] and not settings["name_rules"]:
                raise ValueError(u"Добавьте хотя бы одно правило наименования.")
            if settings["formulas"] and not settings["formula_rules"]:
                raise ValueError(u"Добавьте хотя бы одну формулу.")
        except ValueError as error:
            forms.alert(unicode(error), title=u"Проверьте настройки")
            return

        self.config.child_names = settings["child_names"]
        self.config.unshare_nested = settings["unshare_nested"]
        self.config.shared_parameters_as_type = settings["shared_parameters_as_type"]
        self.config.names = settings["names"]
        self.config.name_case_sensitive = settings["name_case_sensitive"]
        self.config.codes = settings["codes"]
        self.config.formulas = settings["formulas"]
        self.config.name_rules = self.name_rules_text.Text
        self.config.formula_rules = self.formula_rules_text.Text
        script.save_config()
        self.result = settings
        self.Close()

    def cancel_click(self, sender, args):
        self.Close()

def safe_text(value):
    try:
        return unicode(value)
    except Exception:
        try:
            return str(value).decode("utf-8", "replace")
        except Exception:
            return u"<не удалось преобразовать значение в текст>"

def init_log(base_dir):
    global LOG_PATH
    LOG_PATH = os.path.join(base_dir, LOG_FILE_NAME)
    try:
        with codecs.open(LOG_PATH, "a", "utf-8") as log_file:
            log_file.write(u"\n\n=== Запуск {} ===\n".format(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            log_file.write(u"Папка семейств: {}\n".format(safe_text(base_dir)))
        print(u"[Лог] {}".format(LOG_PATH))
    except Exception as log_err:
        LOG_PATH = None
        print(u"[Внимание] Не удалось создать лог-файл: {}".format(safe_text(log_err)))

def log_message(message, exc=None):
    text = safe_text(message)
    if exc:
        text = u"{}\n{}".format(text, safe_text(traceback.format_exc()))

    print(text)
    sys.stdout.flush()

    if not LOG_PATH:
        return

    try:
        with codecs.open(LOG_PATH, "a", "utf-8") as log_file:
            log_file.write(u"[{}] {}\n".format(datetime.datetime.now().strftime("%H:%M:%S"), text))
    except Exception as log_err:
        print(u"[Внимание] Не удалось записать в лог-файл: {}".format(safe_text(log_err)))

def path_info(path):
    try:
        exists = os.path.exists(path)
    except Exception as exists_err:
        exists = u"ошибка проверки: {}".format(safe_text(exists_err))

    try:
        is_file = os.path.isfile(path)
    except Exception as file_err:
        is_file = u"ошибка проверки: {}".format(safe_text(file_err))

    try:
        path_len = len(path)
    except Exception:
        path_len = u"неизвестно"

    return u"Путь: {}\nExists: {}\nIsFile: {}\nДлина пути: {}".format(
        safe_text(path),
        safe_text(exists),
        safe_text(is_file),
        safe_text(path_len)
    )

def is_revit_backup_file(filename):
    return REVIT_BACKUP_RE.search(filename) is not None

def select_families_folder():
    filepath = forms.pick_folder()

    if filepath is None:
        sys.exit()

    return filepath

def get_fam_param(family_doc, para_name):
    params = family_doc.FamilyManager.Parameters
    for param in params:
        if str(param.Definition.Name) == para_name:
            return param
    return None

def set_fam_param_value(family_doc, para_name, value):
    manager = family_doc.FamilyManager
    param = get_fam_param(family_doc, para_name)
    if param:
        manager.Set(param, value)

def set_fam_param_formula(family_doc, para_name, formula):
    manager = family_doc.FamilyManager
    param = get_fam_param(family_doc, para_name)
    if param:
        manager.SetFormula(param, formula)

def get_type_or_inst_param(element, para_name):
    # Сначала ищем параметр экземпляра
    param = element.LookupParameter(para_name)
    if param and not param.IsReadOnly:
        return param

    # Если не нашли или read-only, ищем в типе
    type_param = element.GetElementType().LookupParameter(para_name)
    if type_param and not type_param.IsReadOnly:
        return type_param

    # Если ничего не подошло, вернем None
    return None

def is_file_locked(filepath):
    if not os.path.exists(filepath):
        return False
    try:
        # пробуем открыть с эксклюзивным доступом
        with open(filepath, "r+"):
            return False  # открылся → значит свободен
    except IOError as e:
        if e.errno == 13 or e.errno == 32:  # доступ запрещён / используется другим процессом
            return True
        raise  # если другая ошибка — пробрасываем

def get_duct_connectors(family_doc):
    connectors = FilteredElementCollector(family_doc)\
                            .OfCategory(BuiltInCategory.OST_ConnectorElem)\
                            .WhereElementIsNotElementType()\
                            .ToElements()
    safe_connectors = []
    for connector in connectors:
        try:
            if connector.Domain == Domain.DomainHvac:
                safe_connectors.append(connector)
        except Exception:
            continue
    return safe_connectors

def connect_duct_connectors(family_doc):
    connectors = get_duct_connectors(family_doc)
    if len(connectors) != 2:
        return False

    for connector in connectors:
        param = connector.LookupParameter("Классификация систем")
        if param:
            param.Set(28)
        connectors[0].SetLinkedConnectorElement(connectors[1])

    return True


def is_params_exist(family_doc, family_name):
    param_names = [
        u"ADSK_Наименование",
        u"ADSK_Марка",
        u"ADSK_Код изделия",
        u"ADSK_Завод-изготовитель"
    ]
    params_set = set(
        unicode(param.Definition.Name)
        for param in family_doc.FamilyManager.Parameters
        if param and param.Definition and param.Definition.Name
    )
    is_all_params_exist = True

    for param_name in param_names:
        if param_name not in params_set:
            print(u"[Внимание] В семействе \"{}\" нет параметра \"{}\"".format(family_name, param_name))
            is_all_params_exist = False

    return is_all_params_exist

def trim_adsk_leading_spaces(family_doc):
    manager = family_doc.FamilyManager
    param_names = (u"ADSK_Наименование", u"ADSK_Наименование краткое", u"ADSK_Марка", u"ADSK_Код изделия")
    params = [
        param for param in manager.Parameters
        if unicode(param.Definition.Name) in param_names
        and param.StorageType == StorageType.String
        and not param.IsReadOnly
        and not param.IsDeterminedByFormula
    ]
    if not params:
        return

    original_type = manager.CurrentType
    try:
        for family_type in manager.Types:
            manager.CurrentType = family_type
            for param in params:
                value = family_type.AsString(param)
                if value and value.startswith(u" "):
                    manager.Set(param, value.lstrip(u" "))
    finally:
        if original_type is not None:
            manager.CurrentType = original_type

def make_shared_parameters_type(family_doc):
    """Family-document equivalent of rebinding project parameters as type.

    MakeType retains the existing shared definition; BindingMap.ReInsert is
    for project bindings and must not be used in an RFA document.
    Runs inside the caller's preparation transaction, which rolls back on error.
    """
    manager = family_doc.FamilyManager
    parameters = [parameter for parameter in manager.Parameters
                  if parameter.IsShared and parameter.IsInstance]
    for parameter in parameters:
        name = parameter.Definition.Name
        guid = parameter.GUID
        try:
            timed_call(u"MakeType: {} / {}".format(family_doc.Title, name),
                       manager.MakeType, parameter)
            if parameter.IsInstance or not parameter.IsShared or parameter.GUID != guid:
                raise RuntimeError(u"Revit не сохранил общий параметр типоразмера с исходным GUID.")
        except Exception as error:
            raise RuntimeError(u"Не удалось сделать общий параметр «{}» параметром типа: {}".format(
                name, error))
    return len(parameters)


def process_adsk_parameters(family_doc, family_name, settings):
    if settings["shared_parameters_as_type"]:
        count = timed_call(u"Перевод общих параметров в параметры типа",
                           make_shared_parameters_type, family_doc)
        log_message(u"[Параметры] Переведено общих параметров в параметры типа: {}".format(count))

    timed_call(u"Удаление начальных пробелов ADSK по типоразмерам", trim_adsk_leading_spaces, family_doc)
    timed_call(u"Проверка наличия ADSK-параметров", is_params_exist, family_doc, family_name)

    if settings["child_names"]:
        timed_call(u"Исключение вложений из наименования", process_nested_families, family_doc)

    if settings["names"]:
        timed_call(u"Назначение наименования установки", set_installation_name,
                   family_doc, family_name, settings["name_rules"], settings["name_case_sensitive"])

    if settings["codes"]:
        timed_call(u"Очистка кода изделия", set_fam_param_value, family_doc, "ADSK_Код изделия", "")
    if settings["formulas"]:
        for param_name, formula in settings["formula_rules"]:
            timed_call(u"Назначение формулы: {}".format(param_name),
                       set_fam_param_formula, family_doc, param_name, formula)

    return True

def process_nested_families(family_doc):
    nested_families = FilteredElementCollector(family_doc)\
        .OfClass(FamilyInstance)\
        .ToElements()

    for nested_family in nested_families:
        name_param = get_type_or_inst_param(nested_family, "ADSK_Наименование")
        if name_param:
            name_param.Set("!Не учитывать")

def set_installation_name(family_doc, family_name, name_rules, case_sensitive=True):
    search_name = family_name if case_sensitive else unicode(family_name).lower()
    for key, value in name_rules:
        search_key = key if case_sensitive else unicode(key).lower()
        if search_key in search_name:
            set_fam_param_value(family_doc, "ADSK_Наименование", value)
            break

def ensure_output_dirs(base_dir):
    done_dir = os.path.join(base_dir, FOLDER_DONE)
    archive_dir = os.path.join(base_dir, FOLDER_ARCHIVE)
    for d in (done_dir, archive_dir):
        if not os.path.exists(d):
            os.makedirs(d)
    return done_dir, archive_dir

def move_copy_family(file_path, dst_dir, copy = False):
    dst_path = os.path.join(dst_dir, os.path.basename(file_path))
    operation = u"копирование" if copy else u"перемещение"

    if os.path.exists(dst_path) and copy: # Когда копируем бэкапы не надо затирать уже лежащие бэкапы
        log_message(u"[Инфо] Бэкап уже существует, повторное копирование пропущено:\n{}".format(path_info(dst_path)))
        return True

    if not os.path.exists(file_path):
        log_message(u"[Ошибка] Не найден исходный файл для операции \"{}\".\n{}".format(operation, path_info(file_path)))
        return False

    if not os.path.isdir(dst_dir):
        log_message(u"[Ошибка] Не найдена папка назначения для операции \"{}\".\n{}".format(operation, path_info(dst_dir)))
        return False

    try:
        if not copy:
            shutil.move(file_path, dst_path)
        else:
            shutil.copy(file_path, dst_path)
        return True
    except Exception as move_err:
        log_message(
            u"[Внимание] Не удалось выполнить {} файла.\nИсходный файл:\n{}\nПапка назначения:\n{}\nПуть назначения:\n{}\nОшибка: {}".format(
                operation,
                path_info(file_path),
                path_info(dst_dir),
                path_info(dst_path),
                safe_text(move_err)
            ),
            move_err
        )
        return False

def remove_backups(base_dir):
    for filename in os.listdir(base_dir):
        if is_revit_backup_file(filename):
            src = os.path.join(base_dir, filename)
            try:
                if os.path.isfile(src):
                    os.remove(src)
                    log_message(u"[Инфо] Удален резервный файл Revit: {}".format(src))
            except Exception as remove_err:
                log_message(
                    u"[Внимание] Не удалось удалить резервный файл Revit.\n{}\nОшибка: {}".format(
                        path_info(src),
                        safe_text(remove_err)
                    ),
                    remove_err
                )

def main():
    window = SettingsWindow()
    window.ShowDialog()
    settings = window.result
    if settings is None:
        return

    families_folder = select_families_folder()
    init_log(families_folder)
    configure_timing(log_message)
    log_message(u"[Настройки] Общие параметры в тип: {}; необщие вложения: {}".format(
        settings["shared_parameters_as_type"], settings["unshare_nested"]))

    try:
        done_dir, archive_dir = ensure_output_dirs(families_folder)
    except Exception as dirs_err:
        log_message(u"[Ошибка] Не удалось создать папки вывода в выбранной папке.\n{}\nОшибка: {}".format(
            path_info(families_folder),
            safe_text(dirs_err)
        ), dirs_err)
        forms.alert(u"Не удалось создать папки вывода.\nПодробности в выводе pyRevit и лог-файле.", title=u"Пересоздать фитинги")
        return

    try:
        family_files = [
            os.path.join(families_folder, f)
            for f in os.listdir(families_folder)
            if f.lower().endswith('.rfa') and not is_revit_backup_file(f)
        ]
    except Exception as list_err:
        log_message(u"[Ошибка] Не удалось прочитать выбранную папку.\n{}\nОшибка: {}".format(
            path_info(families_folder),
            safe_text(list_err)
        ), list_err)
        forms.alert(u"Не удалось прочитать выбранную папку.\nПодробности в выводе pyRevit и лог-файле.", title=u"Пересоздать фитинги")
        return

    if not family_files:
        forms.alert(u"В папке нет файлов .rfa!\n" + families_folder)
        return

    for family_path in family_files:
        log_message(u"[Инфо] Обработка семейства:\n{}".format(path_info(family_path)))

        if not timed_call(u"Архивирование: {}".format(family_path),
                          move_copy_family, family_path, archive_dir, copy=True):
            log_message(u"[Пропущено] Семейство не обработано, потому что не удалось создать бэкап:\n{}".format(path_info(family_path)))
            continue

        if not os.path.exists(family_path):
            log_message(u"[Пропущено] Файл отсутствует перед открытием в Revit:\n{}".format(path_info(family_path)))
            continue

        try:
            file_locked = timed_call(u"Проверка блокировки файла", is_file_locked, family_path)
        except Exception as lock_err:
            log_message(
                u"[Ошибка] Не удалось проверить доступность файла перед открытием.\n{}\nОшибка: {}".format(
                    path_info(family_path),
                    safe_text(lock_err)
                ),
                lock_err
            )
            continue

        if file_locked:
            log_message(u"[Пропущено] Документ доступен только для чтения:\n{}".format(path_info(family_path)))
            continue

        updated = False
        saved_successfully = False
        family_doc = None
        t = None

        try:
            model_path = ModelPathUtils.ConvertUserVisiblePathToModelPath(family_path)
            open_opts = OpenOptions()
            family_doc = timed_call(u"OpenDocumentFile: {}".format(family_path),
                                    app.OpenDocumentFile, model_path, open_opts)
        except Exception as open_err:
            log_message(
                u"[Ошибка открытия] Revit не смог открыть файл семейства.\n{}\nОшибка: {}".format(
                    path_info(family_path),
                    safe_text(open_err)
                ),
                open_err
            )
            continue

        try:
            t = Transaction(family_doc, "Подготовка семейств")
            timed_call(u"Начало транзакции подготовки", t.Start)

            family_name = os.path.splitext(os.path.basename(family_path))[0]
            timed_call(u"Обработка параметров: {}".format(family_name),
                       process_adsk_parameters, family_doc, family_name, settings)

            if timed_call(u"Обработка воздуховодных соединителей", connect_duct_connectors, family_doc):
                updated = True

            timed_call(u"Commit транзакции подготовки", t.Commit)

            if settings["unshare_nested"]:
                from nested_families import make_all_nested_not_shared
                count = timed_call(u"Все уровни вложений: {}".format(family_name),
                                   make_all_nested_not_shared, family_doc)
                log_message(u"[Вложения] Заменено общих вложений: {}".format(count))

            timed_call(u"Save: {}".format(family_path), family_doc.Save)
            saved_successfully = True

        except Exception as e:
            log_message(u"[Ошибка обработки] {}\nОшибка: {}".format(path_info(family_path), safe_text(e)), e)
            if t and t.HasStarted() and not t.HasEnded():
                try:
                    timed_call(u"Откат транзакции подготовки", t.RollBack)
                except Exception as rollback_err:
                    log_message(u"[Внимание] Не удалось откатить транзакцию.\nОшибка: {}".format(safe_text(rollback_err)), rollback_err)
        finally:
            if family_doc:
                try:
                    timed_call(u"Close: {}".format(family_path), family_doc.Close, False)
                except Exception as close_err:
                    log_message(u"[Внимание] Не удалось закрыть документ семейства.\n{}\nОшибка: {}".format(
                        path_info(family_path),
                        safe_text(close_err)
                    ), close_err)

        if updated and saved_successfully:
            timed_call(u"Перемещение в Готово: {}".format(family_path),
                       move_copy_family, family_path, done_dir)

    try:
        timed_call(u"Удаление резервных файлов Revit", remove_backups, families_folder)
    except Exception as cleanup_err:
        log_message(u"[Внимание] Ошибка при удалении резервных файлов Revit.\nОшибка: {}".format(safe_text(cleanup_err)), cleanup_err)

    log_message(u"[Готово] Обработка завершена. Лог: {}".format(safe_text(LOG_PATH)))

main()
