\version "2.24.3"

% Synthetic fixture for the ScoreHalo Kaggle bundle.
% Original material, no copyright, no personal data.
% Two pages, grand staff, plain C major so a wrong clef or a wrong octave
% shows up immediately in the MusicXML.

\paper {
  #(set-paper-size "letter")
  top-margin = 20\mm
  bottom-margin = 20\mm
  left-margin = 20\mm
  right-margin = 20\mm
}

global = {
  \key c \major
  \time 4/4
  \tempo "Andante" 4 = 92
}

rightOne = \relative c'' {
  \global
  c4 d e f | g2 e2 | f4 g a g | f2 e2 |
  \break
  d4 e f g | a2 g2 | f4 e d c | c1 |
}

leftOne = \relative c {
  \global
  \clef bass
  c2 g2 | c2 c2 | f,2 c2 | f2 c2 |
  \break
  g2 d'2 | g,2 c2 | f,2 g2 | c,1 |
}

rightTwo = \relative c'' {
  \global
  e4 f g a | b2 a2 | g4 f e d | e1 |
  \break
  a4 b c b | a2 g2 | f4 g a f | e1 |
}

leftTwo = \relative c {
  \global
  \clef bass
  c2 f,2 | g2 f2 | c'2 g2 | c,2 g'2 |
  \break
  f2 g2 | c,2 f2 | d2 g2 | c,1 |
}

\book {
  \header {
    title = "ScoreHalo synthetic fixture"
    subtitle = "generated, not scanned"
    composer = "generated"
    tagline = ##f
  }
  \score {
    \new PianoStaff <<
      \new Staff = "rh" { \rightOne }
      \new Staff = "lh" { \leftOne }
    >>
    \layout { }
  }
  \pageBreak
  \score {
    \new PianoStaff <<
      \new Staff = "rh" { \rightTwo }
      \new Staff = "lh" { \leftTwo }
    >>
    \layout { }
  }
}
