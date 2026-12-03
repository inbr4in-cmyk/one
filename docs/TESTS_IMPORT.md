# Loading level tests from the school's files

The school's tests come as Word files with separate answer keys and audio. The tests and their keys are **never
committed to this repository** (it is public): every test is turned into one JSON file on the owner's computer, copied
to the server together with its audio and loaded by a job.

```
python -m app.jobs tests-import-preview /root/tests-import     # checks every file, saves nothing
python -m app.jobs tests-import-fix     /root/tests-import     # loads; audio goes to storage/test-media
```

The preview lists `loaded` (stages, questions, points, minutes, how many answers a person checks), `skipped` and
`errors` per file. A test of the same title on the level is replaced when no group has used it, and left alone when
one has. Run the job as the application's user so the audio files belong to it.

## One file = one test

```json
{
  "level": "Beginner",
  "kind": "progress",
  "title": "Progress Test 1",
  "parts": [
    {"id": "g1", "section": "Grammar", "title": "Complete the sentences with the correct form of the verb be", "minutes": 6,
     "hint": "Example: I am a student.",
     "questions": [
       {"kind": "input", "text": "I ___ from Spain.", "accept": ["am", "'m"]},
       {"kind": "single", "text": "___ are you from?", "options": ["Where", "Who", "How"], "correct": [0]}
     ]},
    {"id": "r1", "section": "Reading", "title": "Read the text and choose True or False", "minutes": 8,
     "text_title": "Anna's Sunday", "text": "Anna lives in ...",
     "questions": [{"kind": "single", "text": "Anna is a student.", "options": ["True", "False"], "correct": [0]}]},
    {"id": "l1", "section": "Listening", "title": "Listen and choose", "minutes": 3, "audio": "beg-pt1-listening-1.mp3",
     "questions": [{"kind": "single", "text": "...", "options": ["...", "..."], "correct": [1]}]},
    {"id": "w1", "section": "Writing", "title": "Writing", "minutes": 10, "hint": "Write about 50 words.",
     "questions": [{"kind": "text", "text": "Describe your best friend.", "points": 10}]},
    {"id": "s1", "section": "Speaking", "title": "Speaking", "minutes": 10, "seconds": 100,
     "questions": [{"kind": "video", "text": "What do you do on a normal day?", "points": 2}]}
  ]
}
```

- `level`: the level's name as in Справочники (case does not matter). `kind`: `progress` or `final`.
  `title`: «Progress Test 1», «Progress Test 2», «Final Test».
- A part is one page with its own time, in the paper's order. `id`: lower-case letters and digits, unique in the test.
  `minutes`: from the paper («6 мин»); when the paper gives none, share the section's time between its exercises.
- `words`: the word bank of an exercise, shown above its questions. `text_title`/`text`: the reading text.
  `seconds`: speaking, time for one answer.
- `audio`: a file name only, lower-case latin letters, digits, `-`, `_`, ending `.mp3` or `.m4a`; the file lies in the
  same folder. Rename the school's files (`beg-pt1-listening-1.mp3`).
- Question kinds:
  - `single`: one right option. «Underline the correct word: I am / is / are» becomes text `I ___ a student.` with the
    options; True/False and a/b/c the same way. `correct` is the index from 0.
  - `input`: the pupil types the answer; `accept` lists every spelling the key allows (short and full forms, both
    variants where the key gives two). Case, spaces, the final dot and the kind of apostrophe are ignored. Word order
    tasks: the whole sentence. Write the gap as `___` and keep the word in brackets: `She ___ (be) a teacher.`
  - `text`: writing, marked by a person. `video`: speaking, recorded by the camera, marked by a person.
  - `points`: 1 unless set; the sum of a section must equal the paper's («Grammar /30»).
- The example line of an exercise goes to the part's `hint`, not to the questions.
- An exercise that needs a picture the page cannot show is left out and listed for the methodist.

Every loaded test is then tried by the methodist with «Пройти самому» before a group takes it.
