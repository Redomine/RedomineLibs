using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Packaging;
using System.Linq;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace Redomine.NavisClashSkipReview
{
    internal static class Workbook
    {
        private static readonly XNamespace Main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
        private const string Relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/";

        internal static Dictionary<string, HashSet<int>> Read(string path, List<string> issues)
        {
            var sheets = new Dictionary<string, HashSet<int>>(StringComparer.OrdinalIgnoreCase);
            using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            using (var package = Package.Open(stream, FileMode.Open, FileAccess.Read))
            {
                var book = Part(package, package.GetRelationshipsByType(Relations + "officeDocument").Single());
                var shared = book.GetRelationshipsByType(Relations + "sharedStrings").SingleOrDefault();
                var strings = shared == null ? new string[0] : Load(Part(package, shared))
                    .Descendants(Main + "si").Select(CellText).ToArray();
                foreach (var sheet in Load(book).Descendants(Main + "sheet"))
                {
                    string name = XmlConvert.DecodeName((string)sheet.Attribute("name")).Trim();
                    var rel = book.GetRelationship((string)sheet.Attribute(XName.Get("id", Relations.TrimEnd('/'))));
                    if (rel.RelationshipType != Relations + "worksheet") continue;
                    var numbers = new HashSet<int>();
                    string numberColumn = null, statusColumn = null;
                    foreach (var row in Load(Part(package, rel)).Descendants(Main + "row"))
                    {
                        var cells = row.Elements(Main + "c").ToDictionary(
                            c => Regex.Match((string)c.Attribute("r"), @"^[A-Z]+").Value,
                            c => Value(c, strings).Trim());
                        if (numberColumn == null)
                        {
                            var number = cells.FirstOrDefault(c => c.Value == "№");
                            var status = cells.FirstOrDefault(c => Same(c.Value, "Статус"));
                            if (number.Key != null && status.Key != null)
                            {
                                numberColumn = number.Key;
                                statusColumn = status.Key;
                            }
                            continue;
                        }
                        if (!cells.TryGetValue(statusColumn, out var value) || !Same(value, "Пропуск")) continue;
                        if (cells.TryGetValue(numberColumn, out var id) && int.TryParse(id, out int numberId) && numberId > 0)
                            numbers.Add(numberId);
                        else issues.Add(name + ", строка " + (string)row.Attribute("r") + " — некорректный №");
                    }
                    if (numberColumn == null) issues.Add(name + " — не найдены заголовки № и Статус");
                    if (numbers.Count > 0) sheets.Add(name, numbers);
                }
            }
            return sheets;
        }

        private static bool Same(string a, string b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
        private static string CellText(XElement item) => string.Concat(item.Descendants(Main + "t").Select(t => t.Value));
        private static string Value(XElement cell, string[] strings)
        {
            string value = (string)cell.Element(Main + "v") ?? "";
            switch ((string)cell.Attribute("t"))
            {
                case "s": return strings[int.Parse(value)];
                case "inlineStr": return CellText(cell);
                default: return value;
            }
        }

        private static PackagePart Part(Package package, PackageRelationship rel) =>
            package.GetPart(PackUriHelper.ResolvePartUri(rel.SourceUri, rel.TargetUri));

        private static XDocument Load(PackagePart part)
        {
            using (var stream = part.GetStream())
            using (var reader = XmlReader.Create(stream, new XmlReaderSettings { XmlResolver = null }))
                return XDocument.Load(reader);
        }
    }
}
