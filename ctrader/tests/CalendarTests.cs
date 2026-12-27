using System;
using System.Collections.Generic;
using System.Linq;
using cAlgo.Robots;
using Xunit;

namespace Entry5.Tests
{
    public class CalendarTests
    {
        [Fact]
        public void NewYorkTime_matches_the_tz_database_every_half_hour_2005_to_2030()
        {
            TimeZoneInfo tz;
            try { tz = TimeZoneInfo.FindSystemTimeZoneById("America/New_York"); }
            catch (Exception) { tz = TimeZoneInfo.FindSystemTimeZoneById("Eastern Standard Time"); }
            int n = 0;
            for (var t = new DateTime(2005, 1, 1, 0, 0, 0, DateTimeKind.Utc); t.Year <= 2030; t = t.AddMinutes(30))
            {
                var want = TimeZoneInfo.ConvertTimeFromUtc(t, tz);
                var got = E5Calendar.ToNewYork(t);
                if (want != got) Assert.Fail("UTC " + t.ToString("u") + ": tz database " + want.ToString("u") + ", own rule " + got.ToString("u"));
                n++;
            }
            Assert.True(n > 400000);
        }

        [Theory]
        [InlineData("2026-03-08 06:59", "2026-03-08 01:59")]   // last minute of winter time
        [InlineData("2026-03-08 07:00", "2026-03-08 03:00")]   // clocks go forward
        [InlineData("2026-11-01 05:59", "2026-11-01 01:59")]   // last minute of summer time
        [InlineData("2026-11-01 06:00", "2026-11-01 01:00")]   // clocks go back
        [InlineData("2026-12-28 14:30", "2026-12-28 09:30")]
        [InlineData("2026-07-01 13:30", "2026-07-01 09:30")]
        [InlineData("2027-03-14 07:00", "2027-03-14 03:00")]
        [InlineData("2027-11-07 06:00", "2027-11-07 01:00")]
        public void NewYorkTime_at_the_changeovers(string utc, string ny)
        {
            var u = DateTime.SpecifyKind(DateTime.Parse(utc, System.Globalization.CultureInfo.InvariantCulture), DateTimeKind.Utc);
            Assert.Equal(DateTime.Parse(ny, System.Globalization.CultureInfo.InvariantCulture), E5Calendar.ToNewYork(u));
        }

        [Fact]
        public void ToUtc_is_the_inverse_of_ToNewYork_during_the_session()
        {
            for (var d = new DateTime(2005, 1, 1); d.Year <= 2030; d = d.AddDays(1))
                foreach (int minute in new[] { 420, 570, 780, 959, 960, 1020 })
                {
                    var ny = d.AddMinutes(minute);
                    Assert.Equal(ny, E5Calendar.ToNewYork(E5Calendar.ToUtc(ny)));
                }
        }

        [Theory]
        // dates given in the task as certain
        [InlineData("2026-04-03")]   // Good Friday
        [InlineData("2027-03-26")]   // Good Friday
        [InlineData("2026-11-26")]   // Thanksgiving
        [InlineData("2027-06-18")]   // Juneteenth kept on Friday
        [InlineData("2026-07-03")]   // Independence Day kept on Friday
        [InlineData("2027-12-24")]   // Christmas kept on Friday
        // others
        [InlineData("2026-01-01")]
        [InlineData("2026-01-19")]
        [InlineData("2026-02-16")]
        [InlineData("2026-05-25")]
        [InlineData("2026-06-19")]
        [InlineData("2026-09-07")]
        [InlineData("2026-12-25")]
        [InlineData("2027-07-05")]   // Independence Day on a Sunday, kept on Monday
        [InlineData("2028-12-25")]
        [InlineData("2029-01-01")]
        [InlineData("2030-04-19")]
        [InlineData("2023-01-02")]   // New Year on a Sunday, kept on Monday
        [InlineData("2022-06-20")]   // first Juneteenth closure, kept on Monday
        [InlineData("2021-12-24")]
        [InlineData("2018-12-05")]   // one-off closures
        [InlineData("2012-10-29")]
        [InlineData("2012-10-30")]
        [InlineData("2007-01-02")]
        [InlineData("2025-01-09")]
        [InlineData("2019-04-19")]
        [InlineData("2008-03-21")]
        public void Full_holidays(string date)
        {
            Assert.Equal(E5DayKind.Holiday, E5Calendar.DayKind(DateTime.Parse(date, System.Globalization.CultureInfo.InvariantCulture)));
        }

        [Theory]
        [InlineData("2026-11-27")]
        [InlineData("2026-12-24")]
        [InlineData("2026-07-02")]
        [InlineData("2027-11-26")]
        [InlineData("2028-07-03")]
        [InlineData("2028-11-24")]
        [InlineData("2029-07-03")]
        [InlineData("2029-12-24")]
        [InlineData("2030-07-03")]
        [InlineData("2030-12-24")]
        [InlineData("2025-07-03")]
        [InlineData("2025-12-24")]
        [InlineData("2024-07-03")]
        [InlineData("2019-11-29")]
        public void Early_closes(string date)
        {
            Assert.Equal(E5DayKind.HalfDay, E5Calendar.DayKind(DateTime.Parse(date, System.Globalization.CultureInfo.InvariantCulture)));
        }

        [Theory]
        [InlineData("2026-12-28")]
        [InlineData("2026-12-31")]   // New Year's Eve is a full day
        [InlineData("2027-12-31")]   // New Year 2028 falls on a Saturday: no closure on the Friday before
        [InlineData("2027-07-02")]   // Friday before Independence Day kept on Monday: full day
        [InlineData("2027-12-23")]
        [InlineData("2021-06-18")]   // Juneteenth not yet an exchange holiday
        [InlineData("2020-07-02")]
        [InlineData("2026-10-12")]   // Columbus Day: open
        [InlineData("2026-11-11")]   // Veterans Day: open
        [InlineData("2026-04-06")]   // Easter Monday: open
        public void Normal_days(string date)
        {
            Assert.Equal(E5DayKind.Normal, E5Calendar.DayKind(DateTime.Parse(date, System.Globalization.CultureInfo.InvariantCulture)));
        }

        [Fact]
        public void Whole_table_2026_to_2030()
        {
            var holidays = new[]
            {
                "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
                "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
                "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23", "2028-12-25",
                "2029-01-01", "2029-01-15", "2029-02-19", "2029-03-30", "2029-05-28", "2029-06-19", "2029-07-04", "2029-09-03", "2029-11-22", "2029-12-25",
                "2030-01-01", "2030-01-21", "2030-02-18", "2030-04-19", "2030-05-27", "2030-06-19", "2030-07-04", "2030-09-02", "2030-11-28", "2030-12-25",
            };
            var early = new[]
            {
                "2026-07-02", "2026-11-27", "2026-12-24", "2027-11-26", "2028-07-03", "2028-11-24",
                "2029-07-03", "2029-11-23", "2029-12-24", "2030-07-03", "2030-11-29", "2030-12-24",
            };
            var gotH = new List<string>();
            var gotE = new List<string>();
            for (var d = new DateTime(2026, 1, 1); d.Year <= 2030; d = d.AddDays(1))
            {
                var k = E5Calendar.DayKind(d);
                if (k == E5DayKind.Holiday) gotH.Add(d.ToString("yyyy-MM-dd"));
                if (k == E5DayKind.HalfDay) gotE.Add(d.ToString("yyyy-MM-dd"));
            }
            Assert.Equal(holidays.OrderBy(x => x), gotH);
            Assert.Equal(early.OrderBy(x => x), gotE);
        }

        [Fact]
        public void Weekends_are_weekends_and_holidays_never_fall_on_them()
        {
            for (var d = new DateTime(2005, 1, 1); d.Year <= 2030; d = d.AddDays(1))
            {
                bool we = d.DayOfWeek == DayOfWeek.Saturday || d.DayOfWeek == DayOfWeek.Sunday;
                Assert.Equal(we, E5Calendar.DayKind(d) == E5DayKind.Weekend);
            }
            // nine or ten full holidays a year, plus the one-off closures
            for (int y = 2005; y <= 2030; y++)
            {
                int n = 0;
                for (var d = new DateTime(y, 1, 1); d.Year == y; d = d.AddDays(1)) if (E5Calendar.DayKind(d) == E5DayKind.Holiday) n++;
                Assert.InRange(n, 8, 11);
            }
        }
    }
}
