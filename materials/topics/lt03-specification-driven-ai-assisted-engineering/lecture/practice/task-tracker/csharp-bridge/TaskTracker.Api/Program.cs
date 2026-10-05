using TaskTracker.Api;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddSingleton<IClock, DemoClock>();
builder.Services.AddSingleton<ITaskParser, DemoTaskParser>();
builder.Services.AddSingleton<TaskStore>();

var app = builder.Build();

app.MapGet("/tasks", (TaskStore store) => Results.Ok(store.All));

app.MapPost("/tasks/parse", async (
    ParseTaskRequest request,
    ITaskParser parser,
    IClock clock,
    TaskStore store,
    CancellationToken cancellationToken) =>
{
    if (string.IsNullOrWhiteSpace(request.Text) || request.Text.Length > 500)
    {
        return Results.Problem(
            statusCode: StatusCodes.Status422UnprocessableEntity,
            title: "Текст має містити від 1 до 500 символів.");
    }

    var proposal = await parser.ParseAsync(request.Text, clock.Today, cancellationToken);
    var checkedProposal = TaskPolicy.Apply(request.Text, proposal, clock.Today);
    if (checkedProposal.Title.Length is < 1 or > 200 ||
        checkedProposal.DueDate < clock.Today ||
        checkedProposal.Priority is not ("low" or "medium" or "high"))
    {
        return Results.Problem(
            statusCode: StatusCodes.Status422UnprocessableEntity,
            title: "Пропозиція не пройшла перевірку застосунку.");
    }

    var task = store.Add(checkedProposal);
    var response = new ParseTaskResponse(
        task.Id,
        task.Title,
        task.DueDate,
        task.Priority,
        task.Tags,
        Parsed: true,
        Path: "llm",
        Reason: null,
        NeedsReview: false);

    return Results.Json(response, statusCode: StatusCodes.Status201Created);
});

app.Run();

public sealed class TaskStore
{
    private readonly List<TaskItem> _tasks = [];
    private int _nextId = 1;

    public IReadOnlyList<TaskItem> All => _tasks;

    public TaskItem Add(ModelProposal proposal)
    {
        var task = new TaskItem(_nextId++, proposal.Title, proposal.DueDate, proposal.Priority!, proposal.Tags);
        _tasks.Add(task);
        return task;
    }
}

public partial class Program { }
