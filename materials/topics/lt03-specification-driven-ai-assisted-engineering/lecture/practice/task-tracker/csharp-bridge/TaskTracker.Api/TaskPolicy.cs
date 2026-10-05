using System.Text.RegularExpressions;

namespace TaskTracker.Api;

public static partial class TaskPolicy
{
    private static readonly IReadOnlyDictionary<string, DayOfWeek> UkrainianWeekdays =
        new Dictionary<string, DayOfWeek>(StringComparer.OrdinalIgnoreCase)
        {
            ["понеділок"] = DayOfWeek.Monday,
            ["понеділка"] = DayOfWeek.Monday,
            ["вівторок"] = DayOfWeek.Tuesday,
            ["вівторка"] = DayOfWeek.Tuesday,
            ["середу"] = DayOfWeek.Wednesday,
            ["середа"] = DayOfWeek.Wednesday,
            ["четвер"] = DayOfWeek.Thursday,
            ["четверга"] = DayOfWeek.Thursday,
            ["п'ятницю"] = DayOfWeek.Friday,
            ["п'ятниця"] = DayOfWeek.Friday,
            ["п'ятниці"] = DayOfWeek.Friday,
            ["суботу"] = DayOfWeek.Saturday,
            ["субота"] = DayOfWeek.Saturday,
            ["неділю"] = DayOfWeek.Sunday,
            ["неділя"] = DayOfWeek.Sunday
        };

    public static ModelProposal Apply(string text, ModelProposal proposal, DateOnly today)
    {
        var title = proposal.Title.Trim();
        var priority = NormalizePriority(proposal.Priority);
        var dueDate = proposal.DueDate;

        var weekdayMatch = WeekdayPattern().Match(text);
        if (weekdayMatch.Success && UkrainianWeekdays.TryGetValue(weekdayMatch.Groups["day"].Value, out var weekday))
        {
            dueDate = NearestWeekday(today, weekday);
        }

        if (HasLowUrgencyCue(text) && !HasHighUrgencyCue(text))
        {
            priority = "low";
        }

        var tags = proposal.Tags
            .Select(tag => tag.Trim().TrimStart('#').ToLowerInvariant())
            .Where(tag => tag.Length > 0)
            .Distinct(StringComparer.Ordinal)
            .Take(5)
            .ToArray();

        return proposal with { Title = title, DueDate = dueDate, Priority = priority, Tags = tags };
    }

    private static string NormalizePriority(string? value) => value switch
    {
        "low" => "low",
        "high" => "high",
        _ => "medium"
    };

    private static DateOnly NearestWeekday(DateOnly today, DayOfWeek target)
    {
        var daysAhead = ((int)target - (int)today.DayOfWeek + 7) % 7;
        return today.AddDays(daysAhead);
    }

    private static bool HasLowUrgencyCue(string text) =>
        text.Contains("не горить", StringComparison.OrdinalIgnoreCase) ||
        text.Contains("не терміново", StringComparison.OrdinalIgnoreCase);

    private static bool HasHighUrgencyCue(string text)
    {
        var positiveUrgencyText = Regex.Replace(
            text,
            @"не\s+терміново",
            "",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        return positiveUrgencyText.Contains("терміново", StringComparison.OrdinalIgnoreCase) ||
               positiveUrgencyText.Contains("негайно", StringComparison.OrdinalIgnoreCase) ||
               positiveUrgencyText.Contains("сьогодні", StringComparison.OrdinalIgnoreCase);
    }

    [GeneratedRegex(@"(?:(?<next>на\s+наступн(?:ий|у|е)\s+)|до\s+)(?<day>понеділ(?:ок|ка)|вівтор(?:ок|ка)|серед(?:у|а)|четвер(?:г)?(?:а)?|п'ятниц(?:ю|я|і)|субот(?:у|а)|неділ(?:ю|я))", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex WeekdayPattern();
}
