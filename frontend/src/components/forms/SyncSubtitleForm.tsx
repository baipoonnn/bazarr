import { FunctionComponent } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Divider,
  LoadingOverlay,
  NumberInput,
  Stack,
  Text,
} from "@mantine/core";
import { useForm } from "@mantine/form";
import { showNotification } from "@mantine/notifications";
import { faInfoCircle } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import {
  useRefTracksByEpisodeId,
  useRefTracksByMovieId,
  useSubtitleAction,
  useSystemSettings,
} from "@/apis/hooks";
import {
  GroupedSelector,
  GroupedSelectorOptions,
  Selector,
} from "@/components/inputs";
import { useModals, withModal } from "@/modules/modals";
import { notification } from "@/modules/task";
import {
  lapseModeOptions,
  qualityMaxFramerateDeviationOptions,
  qualityMaxOffsetSecondsOptions,
  qualityMinScoreOptions,
  syncMaxOffsetSecondsOptions,
} from "@/pages/Settings/SubtitleProcessing/options";
import { fromPython, toPython } from "@/utilities";

const useReferencedSubtitles = (
  mediaType: "episode" | "movie",
  id: number,
  subtitlesPath: string,
) => {
  // We cannot call hooks conditionally, we rely on useQuery "enabled" option to do only the required API call
  const episodeData = useRefTracksByEpisodeId(
    subtitlesPath,
    id,
    mediaType === "episode",
  );
  const movieData = useRefTracksByMovieId(
    subtitlesPath,
    id,
    mediaType === "movie",
  );

  const mediaData = mediaType === "episode" ? episodeData : movieData;

  const subtitles: GroupedSelectorOptions<string>[] = [];

  if (!mediaData.data) {
    return [];
  } else {
    if (mediaData.data.audioTracks.length > 0) {
      const embeddedAudioGroup: GroupedSelectorOptions<string> = {
        group: "Embedded audio tracks",
        items: [],
      };

      subtitles.push(embeddedAudioGroup);

      mediaData.data.audioTracks.forEach((item) => {
        embeddedAudioGroup.items.push({
          value: item.stream,
          label: `${item.name || item.language} (${item.stream})`,
        });
      });
    }

    if (mediaData.data.embeddedSubtitlesTracks.length > 0) {
      const embeddedSubtitlesTrackGroup: GroupedSelectorOptions<string> = {
        group: "Embedded subtitles tracks",
        items: [],
      };

      subtitles.push(embeddedSubtitlesTrackGroup);

      mediaData.data.embeddedSubtitlesTracks.forEach((item) => {
        embeddedSubtitlesTrackGroup.items.push({
          value: item.stream,
          label: `${item.name || item.language} (${item.stream})`,
        });
      });
    }

    if (mediaData.data.externalSubtitlesTracks.length > 0) {
      const externalSubtitlesFilesGroup: GroupedSelectorOptions<string> = {
        group: "External Subtitles files",
        items: [],
      };

      subtitles.push(externalSubtitlesFilesGroup);

      mediaData.data.externalSubtitlesTracks.forEach((item) => {
        if (item) {
          externalSubtitlesFilesGroup.items.push({
            value: item.path,
            label: item.name,
          });
        }
      });
    }

    return subtitles;
  }
};

interface Props {
  selections: FormType.ModifySubtitle[];
  onSubmit?: VoidFunction;
}

interface FormValues {
  reference?: string;
  maxOffsetSeconds?: string;
  noFixFramerate: boolean;
  gss: boolean;
  hi?: boolean;
  forced?: boolean;
  qualityMinScore?: string;
  qualityMaxOffsetSeconds?: string;
  qualityMaxFramerateDev?: string;
  lapseMode?: string;
  lapsePenalty?: number | string;
  lapseConfidence?: number | string;
  lapseSnap?: string;
  lapseForce: boolean;
}

// NumberInput gives "" when cleared; send nothing so the backend uses the setting
const numberOrUndefined = (v?: number | string) =>
  typeof v === "number" ? v : undefined;

const onOffOptions = [
  { label: "On", value: "True" },
  { label: "Off", value: "False" },
];

const SyncSubtitleForm: FunctionComponent<Props> = ({
  selections,
  onSubmit,
}) => {
  if (selections.length === 0) {
    throw new Error("You need to select at least 1 media to sync");
  }

  const { mutateAsync, isPending } = useSubtitleAction();
  const modals = useModals();

  const subtitle = selections[0];

  const mediaType = subtitle.type;
  const id = subtitle.id;
  const subtitlesPath = subtitle.path;

  const subtitles = useReferencedSubtitles(mediaType, id, subtitlesPath!);

  const subsync = useSystemSettings().data?.subsync;
  const useLapse = (subsync?.engine ?? "lapse") === "lapse";

  const form = useForm<FormValues>({
    initialValues: {
      noFixFramerate: false,
      gss: false,
      hi: fromPython(subtitle.hi),
      forced: fromPython(subtitle.forced),
      lapseForce: false,
    },
  });

  const lapseMode = form.values.lapseMode ?? subsync?.lapse_mode ?? "auto";

  return (
    <form
      onSubmit={form.onSubmit(async (parameters) => {
        try {
          await Promise.all(
            selections.map((s) => {
              const form: FormType.ModifySubtitle = {
                ...s,
                reference: parameters.reference,
                maxOffsetSeconds: parameters.maxOffsetSeconds,
                noFixFramerate: toPython(parameters.noFixFramerate),
                gss: toPython(parameters.gss),
                qualityMinScore: parameters.qualityMinScore,
                qualityMaxOffsetSeconds: parameters.qualityMaxOffsetSeconds,
                qualityMaxFramerateDev: parameters.qualityMaxFramerateDev,
                ...(useLapse && {
                  lapseMode: parameters.lapseMode,
                  lapsePenalty:
                    lapseMode === "split"
                      ? numberOrUndefined(parameters.lapsePenalty)
                      : undefined,
                  lapseConfidence: numberOrUndefined(
                    parameters.lapseConfidence,
                  ),
                  lapseSnap: parameters.lapseSnap as PythonBoolean | undefined,
                  lapseForce: toPython(parameters.lapseForce),
                }),
              };
              return mutateAsync({ action: "sync", form });
            }),
          );
          // The sync runs as a background job; its result (or LAPSE's reason for refusing) shows in Jobs
          showNotification(
            notification.info(
              "Sync started",
              `${selections.length} subtitle(s) queued, see Jobs for the result`,
            ),
          );
          onSubmit?.();
          modals.closeSelf();
        } catch {
          showNotification(
            notification.error(
              "Sync failed",
              "An error occurred while syncing subtitles",
            ),
          );
        }
      })}
    >
      <Stack pos="relative">
        <LoadingOverlay visible={isPending} />
        <Alert
          title="Subtitles"
          color="secondary"
          icon={<FontAwesomeIcon icon={faInfoCircle}></FontAwesomeIcon>}
        >
          <Text size="sm">{selections.length} subtitles selected</Text>
        </Alert>
        <GroupedSelector
          clearable
          disabled={subtitles.length === 0 || selections.length !== 1}
          label="Reference"
          placeholder="Default: choose automatically within video file"
          options={subtitles}
          {...form.getInputProps("reference")}
        ></GroupedSelector>
        {useLapse && (
          <>
            <Selector
              clearable
              label="LAPSE Mode"
              options={lapseModeOptions}
              placeholder={`Use default from settings (${subsync?.lapse_mode ?? "auto"})`}
              {...form.getInputProps("lapseMode")}
            ></Selector>
            {lapseMode === "split" && (
              <NumberInput
                label="Split Penalty"
                description="The price each cut pays. Higher means fewer cuts."
                min={1}
                max={100}
                placeholder={
                  subsync?.lapse_penalty
                    ? `Use default from settings (${subsync.lapse_penalty})`
                    : "LAPSE picks one from the file size"
                }
                {...form.getInputProps("lapsePenalty")}
              ></NumberInput>
            )}
            <NumberInput
              label="Confidence"
              description="How far the answer must stand out (sigma) before the subtitle is replaced."
              min={1}
              max={100}
              placeholder={
                subsync?.lapse_confidence
                  ? `Use default from settings (${subsync.lapse_confidence})`
                  : "LAPSE default (8)"
              }
              {...form.getInputProps("lapseConfidence")}
            ></NumberInput>
            <Selector
              clearable
              label="Snap To Picture Cuts"
              options={onOffOptions}
              placeholder={`Use default from settings (${subsync?.lapse_snap ? "on" : "off"})`}
              {...form.getInputProps("lapseSnap")}
            ></Selector>
            <Checkbox
              label="Write the result even when LAPSE is not sure"
              {...form.getInputProps("lapseForce", { type: "checkbox" })}
            ></Checkbox>
          </>
        )}
        {!useLapse && (
          <>
            <Selector
              clearable
              label="Max Offset Seconds"
              options={syncMaxOffsetSecondsOptions}
              placeholder="Use default from settings"
              {...form.getInputProps("maxOffsetSeconds")}
            ></Selector>
            <Checkbox
              label="No Fix Framerate"
              {...form.getInputProps("noFixFramerate")}
            ></Checkbox>
            {!form.values.noFixFramerate && (
              <>
                <Divider></Divider>
                <Text size="sm" fw={500}>
                  Quality Checks (Framerate-Fix Mode)
                </Text>
                <Text size="xs" c="dimmed">
                  These parameters override the settings when framerate-fixing
                  is enabled. Leave empty to use defaults from settings.
                </Text>
                <Selector
                  clearable
                  label="Minimum Quality Score"
                  options={qualityMinScoreOptions}
                  placeholder="Use default from settings"
                  {...form.getInputProps("qualityMinScore")}
                ></Selector>
                <Selector
                  clearable
                  label="Quality Max Offset Seconds"
                  options={qualityMaxOffsetSecondsOptions}
                  placeholder="Use default from settings"
                  {...form.getInputProps("qualityMaxOffsetSeconds")}
                ></Selector>
                <Selector
                  clearable
                  label="Max Framerate Deviation"
                  options={qualityMaxFramerateDeviationOptions}
                  placeholder="Use default from settings"
                  {...form.getInputProps("qualityMaxFramerateDev")}
                ></Selector>
              </>
            )}
            <Checkbox
              label="Golden-Section Search"
              {...form.getInputProps("gss")}
            ></Checkbox>
          </>
        )}
        <Divider></Divider>
        <Button type="submit" loading={isPending}>
          Sync
        </Button>
      </Stack>
    </form>
  );
};

export const SyncSubtitleModal = withModal(SyncSubtitleForm, "sync-subtitle", {
  title: "Sync Subtitle Options",
  size: "lg",
});

export default SyncSubtitleForm;
