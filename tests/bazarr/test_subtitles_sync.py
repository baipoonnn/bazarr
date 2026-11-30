from subtitles import sync as sync_module


class FakeSubSyncer:
    calls = []

    def sync(self, **kwargs):
        self.calls.append(kwargs)


def test_sync_subtitles_reads_default_settings_at_runtime(monkeypatch):
    monkeypatch.setattr(sync_module, "SubSyncer", FakeSubSyncer)
    monkeypatch.setattr(sync_module.jobs_queue, "update_job_name", lambda **kwargs: None)
    monkeypatch.setattr(sync_module.gc, "collect", lambda: None)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync", True)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync_threshold", False)
    monkeypatch.setattr(sync_module.settings.subsync, "max_offset_seconds", 300)
    monkeypatch.setattr(sync_module.settings.subsync, "no_fix_framerate", False)
    monkeypatch.setattr(sync_module.settings.subsync, "gss", False)
    FakeSubSyncer.calls = []

    result = sync_module.sync_subtitles(
        video_path="/media/show/episode.mkv",
        srt_path="/media/show/episode.en.srt",
        srt_lang="en",
        forced=False,
        hi=False,
        percent_score=100,
        sonarr_series_id=1,
        sonarr_episode_id=2,
        job_id=3,
    )

    assert result is True
    assert FakeSubSyncer.calls[0]["max_offset_seconds"] == "300"
    assert FakeSubSyncer.calls[0]["no_fix_framerate"] is False
    assert FakeSubSyncer.calls[0]["gss"] is False


def test_sync_subtitles_preserves_explicit_sync_options(monkeypatch):
    monkeypatch.setattr(sync_module, "SubSyncer", FakeSubSyncer)
    monkeypatch.setattr(sync_module.jobs_queue, "update_job_name", lambda **kwargs: None)
    monkeypatch.setattr(sync_module.gc, "collect", lambda: None)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync", True)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync_threshold", False)
    monkeypatch.setattr(sync_module.settings.subsync, "max_offset_seconds", 600)
    monkeypatch.setattr(sync_module.settings.subsync, "no_fix_framerate", True)
    monkeypatch.setattr(sync_module.settings.subsync, "gss", True)
    FakeSubSyncer.calls = []

    result = sync_module.sync_subtitles(
        video_path="/media/show/episode.mkv",
        srt_path="/media/show/episode.en.srt",
        srt_lang="en",
        forced=False,
        hi=False,
        percent_score=100,
        sonarr_series_id=1,
        sonarr_episode_id=2,
        job_id=3,
        max_offset_seconds="120",
        no_fix_framerate=False,
        gss=False,
        reference="a:0",
        force_sync=True,
    )

    assert result is True
    assert FakeSubSyncer.calls[0]["max_offset_seconds"] == "120"
    assert FakeSubSyncer.calls[0]["no_fix_framerate"] is False
    assert FakeSubSyncer.calls[0]["gss"] is False
    assert FakeSubSyncer.calls[0]["reference"] == "a:0"
    assert FakeSubSyncer.calls[0]["force_sync"] is True


def _quiet_jobs(monkeypatch, names):
    monkeypatch.setattr(sync_module.jobs_queue, "update_job_name",
                        lambda **kwargs: names.append(kwargs["new_job_name"]))
    monkeypatch.setattr(sync_module.jobs_queue, "update_job_progress", lambda **kwargs: None)
    monkeypatch.setattr(sync_module.gc, "collect", lambda: None)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync", True)
    monkeypatch.setattr(sync_module.settings.subsync, "use_subsync_threshold", False)


def test_sync_subtitles_lapse_options_default_then_override(monkeypatch):
    _quiet_jobs(monkeypatch, [])
    monkeypatch.setattr(sync_module, "SubSyncer", FakeSubSyncer)
    monkeypatch.setattr(sync_module.settings.subsync, "lapse_mode", "split")
    monkeypatch.setattr(sync_module.settings.subsync, "lapse_penalty", 6)
    monkeypatch.setattr(sync_module.settings.subsync, "lapse_confidence", 0)
    monkeypatch.setattr(sync_module.settings.subsync, "lapse_snap", True)
    common = dict(video_path="/m/e.mkv", srt_path="/m/e.th.srt", srt_lang="th", forced=False, hi=False,
                  percent_score=100, sonarr_series_id=1, sonarr_episode_id=2, job_id=3)
    FakeSubSyncer.calls = []

    sync_module.sync_subtitles(**common)
    sync_module.sync_subtitles(**common, lapse_mode="nosplit", lapse_confidence=10, lapse_snap=False,
                               lapse_force=True)

    assert FakeSubSyncer.calls[0]["lapse_options"] == {"mode": "split", "penalty": 6, "confidence": 0,
                                                       "snap": True, "force": False}
    assert FakeSubSyncer.calls[1]["lapse_options"] == {"mode": "nosplit", "penalty": 6, "confidence": 10,
                                                       "snap": False, "force": True}


def test_sync_subtitles_failure_names_the_job(monkeypatch):
    names = []
    _quiet_jobs(monkeypatch, names)

    class Refusing:
        def sync(self, **kwargs):
            raise RuntimeError("LAPSE exit 3: the audio does not back this up")

    monkeypatch.setattr(sync_module, "SubSyncer", Refusing)
    result = sync_module.sync_subtitles(video_path="/m/e.mkv", srt_path="/m/e.th.srt", srt_lang="th",
                                        forced=False, hi=False, percent_score=100, job_id=3)

    assert result is False
    assert names[-1] == "Sync failed /m/e.th.srt: LAPSE exit 3: the audio does not back this up"


def test_subsyncer_lapse_engine_end_to_end(monkeypatch, tmp_path):
    """SubSyncer with engine=lapse runs the binary, swaps the result in and logs history."""
    from subtitles.tools import subsyncer as subsyncer_module

    video, srt = tmp_path / "e.mkv", tmp_path / "e.th.srt"
    video.write_bytes(b"")
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nold\n")
    args_file = tmp_path / "args"
    fake = tmp_path / "lapse"
    # writes "synced" to the --output path and reports solid
    fake.write_text('#!/bin/sh\necho "$@" > "%s"\nwhile [ "$1" != "--output" ]; do shift; done\n'
                    'printf "1\\n00:00:03,000 --> 00:00:04,000\\nnew\\n" > "$2"\n'
                    'echo "Listening 50%%" >&2\n'
                    'echo \'{"mode":"auto/recut","verdict":"solid","written":true,"parts":2,'
                    '"offsets":[0,1800],"ratio":1,"sigma":9.5}\'\n' % args_file)
    fake.chmod(0o755)
    history = []
    progress = []
    monkeypatch.setattr(subsyncer_module.settings.subsync, "engine", "lapse")
    monkeypatch.setattr(subsyncer_module.settings.subsync, "lapse_path", str(fake))
    monkeypatch.setattr(subsyncer_module.settings.subsync, "debug", False)
    monkeypatch.setattr(subsyncer_module, "history_log", lambda **kw: history.append(kw["result"].message))
    monkeypatch.setattr(subsyncer_module.jobs_queue, "update_job_progress",
                        lambda **kw: progress.append(kw["progress_value"]))
    monkeypatch.setattr(subsyncer_module.path_mappings, "path_replace_reverse", lambda p: p)

    subsyncer_module.SubSyncer().sync(str(video), str(srt), "th", False, False, "60", True, False,
                                      reference="s:0", sonarr_series_id=1, sonarr_episode_id=2, job_id=3,
                                      lapse_options={"mode": "split", "penalty": 6})

    assert "new" in srt.read_text() and not (tmp_path / "e.th.synced.srt").exists()
    assert args_file.read_text().split()[:5] == [str(video), str(srt), "split", "6", "--sub-track"]
    assert progress == [50]
    assert "LAPSE: mode auto/recut, 2 part(s), offsets +0.00/+1.80 s" in history[0]
