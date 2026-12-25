# Trying one choice on the side (#1883)

A plan. Nothing is built. It waits for the new prices (#314) and for Camille's yes.

## The idea

1. Play a day with today's AI. Stop at one choice where two options were close.
2. Play the rest of that fight from there, once with each option, on the same dice. Do
   that several times with other dice.
3. Score each end with the measured prices: who lives, and what is left for the day.
4. The difference is what that one choice was worth.

The day itself is never made worse. Each try answers one question.

## First, a small test

Before any learning, two questions:

* **How many replays does one choice need** before its answer is more than luck?
* **Does it find a mistake we put in on purpose?** Make the AI misjudge one known thing, and
  see if the differences point at it.

The numbers for passing are written here before anything is played.

## A good first question: where should a wizard stand?

In 20 fights of one hard room (#2177) the wizard fell first in 12 of the 17 lost. The AI
pays nothing for a safe square. It pays 2 points for each square nearer to the closest foe
and takes 2 for each one away (#327). Camille has put a fix off:

> *"defer until there is a framework for evaluating positioning rather than just a static
> score."*

This test could be that framework. The two options are the square the AI picks, and the
best square out of the foes' reach that the wizard can still attack from. The price model
says which end was better. No new hand-set number is needed to ask it.

It is also a fair test of the method: if standing back is worth something, it should show
within a few rounds, in who falls first.

## What has to hold first

* The new prices guess days they have not seen. If not, this can't be done as written, and
  the old way of learning on the fixed game is next in line (1,188 days, about an hour and
  a half).
* Camille says yes, after seeing the prices.
