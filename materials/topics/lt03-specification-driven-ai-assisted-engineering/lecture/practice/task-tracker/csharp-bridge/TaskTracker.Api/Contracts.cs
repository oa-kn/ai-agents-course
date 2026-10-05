using System.Text.Json.Serialization;

namespace TaskTracker.Api;

public sealed record ParseTaskRequest(string? Text);

public sealed record ModelProposal(
    string Title,
    DateOnly? DueDate,
    string? Priority,
    IReadOnlyList<string> Tags);

public sealed record TaskItem(
    int Id,
    string Title,
    [property: JsonPropertyName("due_date")] DateOnly? DueDate,
    string Priority,
    IReadOnlyList<string> Tags);

public sealed record ParseTaskResponse(
    int Id,
    string Title,
    [property: JsonPropertyName("due_date")] DateOnly? DueDate,
    string Priority,
    IReadOnlyList<string> Tags,
    bool Parsed,
    string Path,
    string? Reason,
    [property: JsonPropertyName("needs_review")] bool NeedsReview);

public interface ITaskParser
{
    Task<ModelProposal> ParseAsync(string text, DateOnly today, CancellationToken cancellationToken);
}

public interface IClock
{
    DateOnly Today { get; }
}

public sealed class DemoClock : IClock
{
    // Фіксована дата робить результат відтворюваним у лекційному прикладі.
    public DateOnly Today => new(2026, 10, 12);
}

public sealed class DemoTaskParser : ITaskParser
{
    public Task<ModelProposal> ParseAsync(string text, DateOnly today, CancellationToken cancellationToken)
    {
        // Заглушка навмисно повертає хибний день і середній пріоритет для демонстрації policy.
        var proposal = new ModelProposal(
            Title: "Підготувати звіт",
            DueDate: new DateOnly(2026, 10, 14),
            Priority: "medium",
            Tags: ["звіт"]);

        return Task.FromResult(proposal);
    }
}
