# OpenClass Studio

OpenClass Studio is a local course IDE: AI conversation, editable course documents,
RIDOC files and complete learning history. The same Studio UI and course engine can
be embedded in the hosted OpenClass platform.


Studio reads RIDOC 3.8 courses with independent History changes, named chart series and cross-table calculations. Editing a source cell updates its declared dependents in calculation order. Pending reviews show the affected explanation or question and the current readings; each confirmation binds to those readings. Earlier RIDOC courses remain readable.

## Learning memory

Open the account menu and choose **Learning memory**. Cross-lesson teaching and collecting
statements from new conversations are independent opt-ins. You can pause this lesson,
check the recent references, edit or forget a note, and review your earlier messages before
submitting them to the selected model. Memory is stored on this device, separately from
RIDOC. Check the visible lesson and answers before sharing. Forgetting a note keeps its
original conversation. Practice history has separate controls.

## Course references and branches

In the chat composer, a selected passage or History node can be a quotation, a premise or a replacement. Expand **Course references** under a reply to see its sources and board versions. A missing or changed source is marked unavailable. Saved pointers use the original text version and Unicode range, so they continue to identify the selected passage after reordering and transfer.

Studio restores the selected Lesson path, keeps original question context and the current board distinct, and reads relevant passages from that path. Long conversations are summarized with the selected model connection. Verified prefix summaries stay in local runtime storage. Reading and inspecting an imported course works offline.

## Run locally

Follow a review-course link to practise from saved passages, assess an answer, search earlier learning or open a new review course for the same goals. Practice is private to this local profile. Saved-passage recall works offline; new AI questions use the selected model connection.

For local semantic history search, install `npm ci --prefix integrations/anythingllm` and set `OPENCLASS_STUDIO_LEARNER_EMBEDDING_DIR` to an absolute directory containing the tokenizer and quantized ONNX weights from [multilingual E5 small](https://huggingface.co/MintplexLabs/multilingual-e5-small/tree/4fd851a90ba06323d9428739c08ff91b09a1bfbe). The local search worker makes no network inference calls.

Install Node.js 22.19+ and Python 3.13+. On Windows, run the backend in WSL2 and
open the local Studio URL in your Windows browser.

```sh
npm run studio:setup
npm run studio
```

After updating a checkout, run `npm run studio:setup` to refresh its dependencies.
Setup installs Chromium for checking formula rendering and clipped board content before saving.
For development, run `npm run studio -- --dev`.
The launcher opens http://127.0.0.1:3510/studio. It never registers a platform
account or reads a platform `.env`. Data persists outside the source checkout:
`~/Library/Application Support/OpenClass Studio` on macOS and
`~/.local/share/openclass-studio` on Linux/WSL2. Set
`OPENCLASS_STUDIO_DATA_DIR` to choose another persistent directory.

Editing, saving, importing, exporting and replaying complete RIDOC courses work
without a platform account or internet connection after installation. Cloud AI
requires an internet connection and a supported personal model account or API key.
Personal credentials stay on the device. Platform connection is optional and does
not change ownership of local courses or authorize automatic uploads.

To restore a deleted course, open the avatar menu and choose **Courses on this
device** → **Recently deleted**. Studio keeps deleted courses locally for 30 days.
Check the title and deletion date, then select **Restore and open**. Studio saves
the current board first. If the file changed since the list was loaded, refresh
the list and review the entry before trying again.

Studio opens RIDOC 3.0–3.7 courses, including Board visualizations and the
resources needed to replay them offline. The Board can copy the current reading
from an interactive figure, plot supported selected equations locally, and
export a self-contained HTML view. Select an equation and choose **Plot formula**
in the Board toolbar. See the
[public course specification](https://github.com/Qianhao-Li/agent-package-spec/blob/main/profiles/openclass.lesson/ridoc-v3-mapping.md).

When creating a Board from reference pages, Studio can reproduce a verified figure as a flowchart,
mind map, spatial diagram, data chart or editable table. The selected model checks the proposed
labels, values and relationships against the original pixels. Pictures that require the original
appearance remain as verified crops. Both representations travel with the local course.

To use your OpenClass account credits, open the avatar menu and choose **Sign in
to OpenClass**. The official site opens in another tab. Sign in with a login method
already linked to your account, compare the device code, and approve the connection.
Return to Studio and choose a model marked **Platform quota**. The account and
available credits appear in the connection panel. Available quota models come from
the official service and require verifiable usage for wallet settlement.

**Disconnect platform** revokes this device's authorization. You can also revoke
authorized devices on the official `/studio-connect` page. Local courses remain
saved on the device after signing out.

To enable the preserved AnythingLLM source adapter, install its pinned optional
dependencies with `npm ci --prefix integrations/anythingllm`, then launch with
`OPENCLASS_STUDIO_SOURCE_PROCESSOR=anythingllm npm run studio`. Originals and
derived objects remain in this profile's local source storage. Native ordinary
reading does not require this adapter. Cloud enhancement is a separate capability.

Bounded source tools cannot run general shell commands. Native source shell
inspection requires an isolated runner supplied and verified by its host; this
release fails explicitly when that runner is unavailable. It never falls back
to running those commands on the host.

## Shared packages

`@openclass/studio` exports the Studio React components, host contracts and styles.
It ships TypeScript sources for a Next.js host using `transpilePackages`.
`openclass-core` provides the Python course engine and local ASGI entrypoint.
Platform accounts, billing, repository permissions and distribution services are
provided by the host through explicit interfaces.

## License and course content

OpenClass-authored code is MIT licensed. Dependencies retain their own licenses;
see THIRD_PARTY_NOTICES.md. The code license does not determine the license of
users' courses, sources or other content. Names and logos do not grant permission
to impersonate the official OpenClass service.

## Validation

Run `npm run verify` and `npm run test:e2e`. Real provider calls, platform-credit
acceptance and Windows/WSL2 acceptance are recorded separately from offline tests.
Browser regressions distinguish local/offline flows and account-connection UI
from live official-account authorization and provider billing acceptance.

Bounded Board edits preserve surrounding rich-text nodes and their identities. In an imported RIDOC measurement course, a manual table correction recalculates declared differences and its linked chart in the same revision. An explicitly authorized AI edit can update the same bound results. Earlier chart versions remain available in history. A removed source leaves a labeled snapshot, and an explanation whose recorded inputs changed is marked for review. The offline conformance course in `apps/api/tests/fixtures/bound-measurements.ridoc` uses synthetic values.

For an explanation of a changing relationship, validate each independent input in the saved lesson. Hold the other conditions fixed, operate the input, and record the visible dependent result before and after. Compare a fresh OpenClass lesson with the same natural-language question in ChatGPT. Include playback or direct manipulation, native keyboard controls, reset and offline reopening when the teaching example uses them.

### Teaching visuals

In proactive mode the Board writer plans the learner's initial view, action, observable result and supporting evidence before writing. It checks the assembled reading order and the document layout at page and narrow widths. Shared numeric models use a calculator with independent sliders. Historical observations can use charts tied to comparable table cells. Construction and spatial change can use a working simulation. Targeted edits review their authorized passage. Course packages carry the displayed components and their runtime dependencies.

### Reviewing visual explanations

Studio keeps measured coordinate spacing and checks the denominator of table-based shares.
Related controls in one teaching model can be tested together. A prediction can precede its
explanation, with answer feedback and another attempt. A changed illustration receives a scoped
read-only check against the affected observations. Run
`python3 scripts/score-board-presentations.py < batch.jsonl` on authorized, prefiltered review
events to compare initial and final readings. Missing assessments are counted separately.
These counts describe reviewed teaching steps. Measure learner progress independently.

### Course investigation and revision

In a saved multi-lesson course, ask for a comparison across lessons or send `/course` followed by the question. Use `/course-edit` followed by the requested corrections for a reviewable preview of supported text and formula changes. Confirm with the displayed `/apply` command or use `/discard`. If the course changes, request a fresh preview. Batch edits never span separate course packages. Local operation uses the selected model with structured decisions and the existing RIDOC save boundary. Model access remains optional. Temporary draft checkpoints are scoped to the course and expire after 24 hours.

## 课程节点记忆与前提复核

重新生成按所选问答在当前学习路径上的位置截取前文，旧答案和后面的问答留在原路径。回读会区分生成时的前文、当前顺序及文档版本。打开回答下的「课程依据」可以查看出处、定位本路径上的原文。选择聊天片段时可以指定「引用」「作为前提」或「替代原结论」。替代关系涉及已使用的同一范围时，使用该前提的结论及间接依赖它的推导会提示复核。原答案会保留。单纯引用或检索不会建立推导依赖。

回读仅在获准的课节和路径内按编号、轮次、记录日期和用词查找。已准备本地向量模型 multilingual-e5-small 时可以补充语义候选，模型不可用时沿用文字检索。跨分支只交付本轮明确选择的片段。历史板书交给获准的板书角色。本课的历史和学习目标分开保存。继承的其他作者发言标成课程材料，未知来源不作为当前学生的自述。在已有课节绑定的复习目标按分支隔离，单独创建的复习课程保留原有共享大纲。旧课程无需迁移。

### Multi-turn lesson editing

Enable **Allow AI to edit multiple nodes on request** in the teaching panel. It starts off and is saved locally. Ask Pi to add several separate question and answer pairs, insert follow-ups, or revise multiple earlier replies. Ask explicitly for progressive board writing to add an increment at each teaching stage. Editing earlier exchanges preserves the original branch. Scripted prompts remain course material and do not count as learner responses. The local course is saved once after the full sequence validates.


### Full lessons and resumable batches

With multi-node editing enabled, ask “Use openclass-course to create a complete lesson on percentages with lectures, follow-up questions and a recap. Write the board progressively.” Pi plans the lesson and chooses batches. Existing-turn revisions refer to the original numbering throughout. The course is saved once after review. The switch and drafts stay local to Studio. The selected model provider processes each authorized request.

Pause and resume in the teaching panel, or type “resume lesson composition”. Saved progress survives process restarts and can be discarded separately. The default draft lifetime is seven days from the last checkpoint. Use the same account, model, lesson and branch revision. Changing the saved lesson prevents stale writes.

This integration bundles the teaching compiler and instructions from [OpenClass Course](https://github.com/Qianhao-Li/openclass-course-skill/tree/564ac00e5d698512bfb532171b85d6e2c16cd9fd) under its MIT license. It covers a single lesson, verified materials and independent Pi review. Desktop project discovery, multi-book packaging and publication remain in the standalone skill.
