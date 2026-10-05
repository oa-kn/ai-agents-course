using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using TaskTracker.Api;
using Xunit;

namespace TaskTracker.Api.Tests;

public sealed class ParseTaskTests : IClassFixture<WebApplicationFactory<Program>>
{
    private readonly WebApplicationFactory<Program> _factory;

    public ParseTaskTests(WebApplicationFactory<Program> factory)
    {
        _factory = factory.WithWebHostBuilder(builder => builder.ConfigureTestServices(services =>
        {
            services.RemoveAll<ITaskParser>();
            services.AddSingleton<ITaskParser, ControlledTaskParser>();
        }));
    }

    [Fact]
    public async Task Parse_corrects_model_proposal_and_saves_contract_fields()
    {
        using var client = _factory.CreateClient();
        using var response = await client.PostAsJsonAsync("/tasks/parse", new
        {
            text = "Підготувати звіт до п'ятниці, не горить"
        });

        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
        using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Equal("2026-10-16", json.RootElement.GetProperty("due_date").GetString());
        Assert.False(json.RootElement.GetProperty("needs_review").GetBoolean());
        Assert.False(json.RootElement.TryGetProperty("dueDate", out _));
        Assert.False(json.RootElement.TryGetProperty("needsReview", out _));
        var body = await response.Content.ReadFromJsonAsync<ParseTaskResponse>();
        Assert.NotNull(body);
        Assert.Equal(new DateOnly(2026, 10, 16), body.DueDate);
        Assert.Equal("low", body.Priority);
        Assert.True(body.Parsed);
        Assert.Equal("llm", body.Path);
        Assert.Null(body.Reason);
        Assert.False(body.NeedsReview);

        var saved = await client.GetFromJsonAsync<TaskItem[]>("/tasks");
        Assert.NotNull(saved);
        Assert.Single(saved);
        Assert.Equal(body.Id, saved[0].Id);
        using var savedJson = JsonDocument.Parse(await client.GetStringAsync("/tasks"));
        Assert.Equal("2026-10-16", savedJson.RootElement[0].GetProperty("due_date").GetString());
    }

    [Fact]
    public async Task Blank_text_returns_422()
    {
        using var client = _factory.CreateClient();
        using var response = await client.PostAsJsonAsync("/tasks/parse", new { text = "  " });

        Assert.Equal(HttpStatusCode.UnprocessableEntity, response.StatusCode);
    }

    private sealed class ControlledTaskParser : ITaskParser
    {
        public Task<ModelProposal> ParseAsync(string text, DateOnly today, CancellationToken cancellationToken)
        {
            Assert.Equal(new DateOnly(2026, 10, 12), today);
            return Task.FromResult(new ModelProposal(
                Title: "Підготувати звіт",
                DueDate: new DateOnly(2026, 10, 14),
                Priority: "medium",
                Tags: ["#Звіт", "звіт", ""]));
        }
    }
}
